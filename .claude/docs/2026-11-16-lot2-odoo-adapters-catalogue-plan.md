# Lot 2 — Odoo adapters and model catalogue — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The middleware talks to each Odoo instance through an XML-RPC or a JSON-2 adapter picked by `api_type`, keeps a per-instance model catalogue (synchronised from `ir.model` or added by hand), and never connects to a private address.

**Architecture:**
- `domain/odoo.py` defines the `OdooClient` and `OdooClientFactory` Protocols. `adapters/odoo/` implements them on one shared `httpx.AsyncClient`, whose network backend resolves each host, checks every address against `OutboundPolicy` (`domain/network.py`), and connects to the address it checked.
- A `CatalogueService` runs syncs: at instance creation, on connection changes and on demand. It also manages manual models, persisting through a `CatalogueRepository`.
- Tests never reach the network. Adapters are tested on `httpx.MockTransport`. API tests replace the client factory with a fake declared in `conftest.py`.

**Tech Stack:** FastAPI, SQLAlchemy 2 async + psycopg, Alembic, httpx 0.28 / httpcore 1.0 (becomes a runtime dependency), `xmlrpc.client` (stdlib, encoding only), pytest + pytest-asyncio. UI: Vue 3 + PrimeVue 4 (Aura), TypeScript.

**Spec:** `/home/lma/sandbox/apik-middleware-project/docs/2026-11-13-odoo-adapters-key-rights-design.md`, §4 (approach A), §5.2 (this lot), the `OdooAuthFailed` paragraph of §5.4, §6 (migration 2) and §8 (items to verify). Read them alongside this plan.

## Global Constraints

- Backend root: `/home/lma/sandbox/apik-middleware-project/backend`. Sources in `src/` (import roots: `domain`, `adapters`, `services`, `routes`, `schemas`, `config`). UI root: `/home/lma/sandbox/apik-middleware-project/client`.
- Hexagonal layout:
  - dataclasses and Protocols in `domain/`;
  - SQLAlchemy in `adapters/sqlalchemy/` and Odoo clients in `adapters/odoo/`;
  - logic in `services/`, FastAPI in `routes/`, Pydantic in `schemas/`.
- Error families are mapped in `src/main.py`:
  - existing: `Unauthorized` 401, `Forbidden` 403, `NotFound` 404, `Conflict` 409;
  - new in this lot: `Unprocessable` 422, in the same body shape as request validation errors (Task 2);
  - new in this lot: `OdooError` 502, or 504 for `OdooTimeout`, with body `{"detail": ...}` (Task 3).
- **Unrelated user → 404, never 403. Member on an admin action → 403** (`AccessService.admin_instance`).
- Request bodies use `schemas.common.RequestModel`. PATCH bodies use `PartialUpdate`, which rejects explicit `null`.
- **Fail closed.** Any doubt about an outbound address, an Odoo answer or a credential is an error, never a silent pass.
- The instance's Odoo API key never appears in a response, a log line, an exception message or a `repr`. `Instance.api_key` is already `repr=False`. Request and response bodies sent to Odoo are never logged.
- `APP_ODOO_TIMEOUT_SECONDS` defaults to `60`. `APP_ODOO_ALLOWED_HOSTS` defaults to empty.
- **No test touches the network.** Adapters run on `httpx.MockTransport`. API tests go through the `fake_odoo` fixture (Task 4).
- All code, comments and identifiers in English.
- **Do not `git commit` unless the owner has asked for it.** Commit steps are checkpoints, run only with the owner's go-ahead.
- The tests need the dev database container: `docker compose -p apik-middelware up -d --wait db` from `api/`, or `./dev.sh`.
- UI: build on the ported screens and their helpers:
  - `src/utils/feedback.ts` (`notify`, `confirmAction`), `src/utils/errors.ts` (`notifyError`), `src/utils/format.ts` (`formatDateTime`);
  - `src/composables/useValidation.ts`;
  - `PageHeader.vue`, `EmptyState.vue`;
  - the `.panel*` classes and the `--app-*` / `--p-*` tokens.

## Review Focus

1. **Private targets disguised as public hosts:** `http://2130706433/`, `http://[::ffff:127.0.0.1]/`, or a name with one public and one private A record. All must be refused at connect time. Tests: Task 2.
2. **Odoo credentials rotated while a `uid` is cached:** changing the key in the middleware invalidates the cache. A key revoked on the Odoo side leads to exactly one re-authentication, then `OdooAuthFailed`, never a loop. Tests: Task 3.
3. **Two syncs at once on one instance**, e.g. the Synchronise button while a PATCH triggers a sync: no unique-violation 500, and the catalogue ends up consistent. Test: Task 5.
4. **A failed sync after a good one** keeps the catalogue and `models_synced_at`, and sets `models_sync_error`. The next good sync clears the error. Test: Task 5.
5. **A manual model that Odoo starts returning**, then stops returning: it becomes `sync` at the first sync, then unavailable at the next. Never deleted. Test: Task 5.

---

### Task 1: Lot 2 schema and the `odoo_login` field

**Files:**
- Modify: `src/adapters/sqlalchemy/models/instance.py` (3 columns)
- Create: `src/adapters/sqlalchemy/models/catalogue.py` (`CatalogueEntryModel`)
- Modify: `src/adapters/sqlalchemy/models/__init__.py` (import `catalogue` in the bottom import line)
- Create: `migrations/versions/2026_11_16_1000-<rev>_instance_odoo_login_and_models.py` (down_revision `f7c1b2d3e4a5`)
- Modify: `src/domain/instance.py`, `src/adapters/sqlalchemy/instance.py`
- Modify: `src/schemas/instances/instance.py`, `src/routes/users/instances.py`
- Modify: `tests/conftest.py` (`instance_models` in `TABLES`; `make_instance(owner, name="inst", **overrides)` merges `overrides` into the JSON body)
- Test: `tests/test_instance_odoo_fields_api.py`

**Interfaces:**
- Produces (`domain/instance.py`):
  - `Instance` gains, after `api_key`: `odoo_login: str | None = None`, `models_synced_at: datetime | None = None` and `models_sync_error: str | None = None`;
  - `NewInstance` and `InstanceChanges` gain `odoo_login: str | None = None`.
- Produces (DB), the single Lot 2 migration of spec §6:
  - `instances.odoo_login` (text, nullable);
  - `instances.models_synced_at` (timestamptz, nullable);
  - `instances.models_sync_error` (text, nullable);
  - table `instance_models` exactly as in spec §5.2:
    - `id` PK;
    - `instance_id` FK `ON DELETE CASCADE`, indexed;
    - `model` text, unique with `instance_id`;
    - `name` nullable;
    - `source` text with CHECK `source IN ('sync', 'manual')`;
    - `is_available` boolean, `server_default true`.

  Constraint names come from `NAMING_CONVENTION`. Declare `UniqueConstraint("instance_id", "model")`, which is named `uq_instance_models_instance_id`, and `CheckConstraint(..., name="source")`.
- Mapped class name: `CatalogueEntryModel`, with `__tablename__ = "instance_models"`. The usual `<Name>Model` name would be `InstanceModelModel`, and `InstanceModel` is already the `instances` table.
- Produces (`InstanceResponse`):
  - new fields `odoo_login: str | None = None`, `models_synced_at: datetime | None`, `models_sync_error: str | None`;
  - a `@model_serializer(mode="wrap")` drops `odoo_login` when `role != Role.ADMIN`, so the key is **absent** for members (spec §5.1).
- `_instance_out(instance, role, tz)`: renders `models_synced_at` in `APP_TIMEZONE`, like `_api_key_out`.
- `InstanceCreate` and `InstanceUpdate`:
  - gain `odoo_login: str | None = Field(default=None, min_length=1)`;
  - a `model_validator(mode="after")` raises `ValueError("odoo_login is required when api_type is xmlrpc")` when the body has `api_type == "xmlrpc"` and no `odoo_login`;
  - for `InstanceUpdate`, "has" means the field is in `model_fields_set`.

- [ ] **Step 1: Write the failing API tests** (`tests/test_instance_odoo_fields_api.py`)

- `test_xmlrpc_create_requires_login`:
  - `make_instance`-style POST with `api_type="xmlrpc"` and no login gives 422, and the body's `invalid_fields` messages contain `"odoo_login is required when api_type is xmlrpc"`;
  - the same with `odoo_login="bot@acme.test"` gives 201 and `body["odoo_login"] == "bot@acme.test"`.
- `test_json2_create_without_login`: 201 and `body["odoo_login"] is None` for the admin.
- `test_switch_to_xmlrpc_requires_login`:
  - PATCH `{"api_type": "xmlrpc"}` gives 422;
  - PATCH `{"api_type": "xmlrpc", "odoo_login": "bot"}` gives 200 with `odoo_login == "bot"`.
- `test_null_login_rejected_on_patch`: PATCH `{"odoo_login": null}` gives 422.
- `test_member_never_sees_login`: on an xmlrpc instance with a login and Bob a member of one app, `"odoo_login" not in` Bob's `GET /instances/{id}` body nor in his `GET /instances` item. Alice's body has it.
- `test_sync_status_fields_present`: both `"models_synced_at"` and `"models_sync_error"` are keys of the create response.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_instance_odoo_fields_api.py -v`
Expected: FAIL. The unknown field `odoo_login` is rejected with 422 by `extra="forbid"`.

- [ ] **Step 3: Implement the models, the migration, the domain fields, the schemas and `_instance_out`**

Generate the migration with `uv run alembic revision --autogenerate -m "instance odoo login and models"`, then rename the file to the date pattern above if needed. Check that it contains exactly the columns, table, index and constraints listed in Interfaces, and nothing else.

- [ ] **Step 4: Apply the migration and run all the tests**

Run: `uv run alembic upgrade head && uv run pytest -v`
Expected: all passed, Lot 1 tests included. The test DB is migrated by the session fixture.

- [ ] **Step 5: Checkpoint commit (owner go-ahead only)**

`git commit -m "feat: add odoo_login, sync status and instance_models table"`

---

### Task 2: Outbound URL protection and the shared Odoo HTTP client

**Files:**
- Modify: `pyproject.toml`, `uv.lock`: `uv add "httpx>=0.28.1,<0.29"` then `uv remove --dev httpx`. The upper pin exists because Step 3 replaces a private attribute of `httpx.AsyncHTTPTransport`.
- Create: `src/domain/network.py`
- Create: `src/adapters/odoo/__init__.py` (empty in this task), `src/adapters/odoo/transport.py`
- Modify: `src/config/settings.py`: `odoo_timeout_seconds: float = 60`, `odoo_allowed_hosts: str = ""` (comma-separated)
- Modify: `src/domain/errors.py`, `src/main.py` (handler and lifespan)
- Modify: `src/services/instance.py`, `src/services/__init__.py`
- Test: `tests/test_outbound_policy.py`, `tests/test_odoo_transport.py`, `tests/test_instance_url_api.py`

**Interfaces:**
- Produces (`domain/errors.py`):
  - `class Unprocessable(DomainError)`, a 422 family with `field: str | None = None`;
  - `InstanceUrlNotAllowed(Unprocessable)`: `field = "url"`, message `"Private, loopback, link-local, multicast and unspecified addresses are not allowed"`;
  - `InstanceUrlInvalid(Unprocessable)`: `field = "url"`, message `"URL must use http or https and include a host"`.
- Produces (`main.py`): the `Unprocessable` handler returns 422 with
  `{"detail": "Missing or invalid fields", "missing_fields": [], "invalid_fields": [{"field": exc.field, "message": exc.message}]}`.
- Produces (`domain/network.py`):
  ```python
  def is_public(ip: IPv4Address | IPv6Address) -> bool
      # unwrap ip.ipv4_mapped first; public = ip.is_global and not ip.is_multicast

  @dataclass(frozen=True)
  class OutboundPolicy:
      hostnames: frozenset[str] = frozenset()             # lower-cased
      networks: tuple[IPv4Network | IPv6Network, ...] = ()
      @classmethod
      def parse(cls, raw: str) -> "OutboundPolicy"         # APP_ODOO_ALLOWED_HOSTS
      def address_allowed(self, host: str, ip: IPv4Address | IPv6Address) -> bool
      def check_url(self, url: str) -> None                # save-time check
  ```
  - `parse`: split on commas and strip. Blank entries are ignored. An entry accepted by `ip_network(entry, strict=False)` is a network. Any other entry is a host name.
  - `address_allowed`: `is_public(ip)`, or `host.lower()` is in `hostnames`, or the unwrapped `ip` is in one of `networks`.
  - `check_url`:
    - raises `InstanceUrlInvalid` unless the scheme is `http` or `https` and the host is non-empty (`urllib.parse.urlsplit`);
    - for a literal IP host, raises `InstanceUrlNotAllowed` unless `address_allowed`;
    - `localhost` and `*.localhost` are checked as `127.0.0.1`;
    - any other host name passes: DNS is checked at connect time.
  - **[plan's call]** "Not public" is `not is_global`. That is slightly stricter than spec §5.2: it also refuses shared (100.64/10), documentation and reserved ranges, which is the fail-closed reading.
  - **[plan's call]** The allowlist also applies at save time. Without it, a development Odoo at `http://localhost:8069` could never be saved.
- Produces (`adapters/odoo/transport.py`):
  ```python
  Resolver = Callable[[str, int], Awaitable[list[str]]]   # host, port -> IP strings, in order

  class GuardedNetworkBackend(httpcore.AsyncNetworkBackend):
      def __init__(self, policy: OutboundPolicy,
                   inner: httpcore.AsyncNetworkBackend | None = None,   # default httpcore.AnyIOBackend()
                   resolver: Resolver | None = None)                     # default: loop.getaddrinfo(host, port, type=SOCK_STREAM), de-duplicated
      async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None)
      async def connect_unix_socket(self, path, timeout=None, socket_options=None)  # always httpcore.ConnectError("Unix sockets are not allowed")
      async def sleep(self, seconds: float) -> None                                  # delegates to inner

  class OdooTransport(httpx.AsyncHTTPTransport):
      def __init__(self, policy: OutboundPolicy, backend: httpcore.AsyncNetworkBackend | None = None)

  def make_odoo_http_client(settings: Settings, policy: OutboundPolicy) -> httpx.AsyncClient
  ```
  - `connect_tcp`, in order:
    1. resolve `host`. A `socket.gaierror` or an empty result raises `httpcore.ConnectError(f"Cannot resolve host {host}")`;
    2. if **any** resolved address fails `policy.address_allowed(host, ip)`, raise `httpcore.ConnectError(f"Address not allowed for host {host}")`. The IP is not quoted, so internal DNS cannot be probed through error messages;
    3. return `await inner.connect_tcp(<first checked IP>, port, ...)`.

    TLS still verifies the original host name: httpcore passes the origin host as `server_hostname` to `start_tls`.
  - `OdooTransport.__init__`:
    - calls `super().__init__(trust_env=False)`;
    - then replaces `self._pool` with `httpcore.AsyncConnectionPool(ssl_context=httpx.create_ssl_context(trust_env=False), network_backend=backend or GuardedNetworkBackend(policy))`;
    - httpx 0.28 has no `network_backend` parameter: say so in a comment.
  - `make_odoo_http_client`: `httpx.AsyncClient(transport=OdooTransport(policy), timeout=httpx.Timeout(settings.odoo_timeout_seconds), follow_redirects=False, trust_env=False)`. `trust_env=False` keeps `HTTP(S)_PROXY` from bypassing the check.
- Produces (`main.py` lifespan): `app.state.outbound_policy = OutboundPolicy.parse(settings.odoo_allowed_hosts)` and `app.state.odoo_http = make_odoo_http_client(settings, app.state.outbound_policy)`. `await app.state.odoo_http.aclose()` runs on shutdown, before `engine.dispose()`.
- Produces (`services/__init__.py`): `get_outbound_policy(request) -> OutboundPolicy`, read from `app.state`. `get_instance_service` gains it.
- Produces (`InstanceService`): the constructor gains `policy: OutboundPolicy`. `create_instance` and `update_instance`, when `url` is given, call `policy.check_url(url)` before any DB write.

- [ ] **Step 1: Write the failing tests**

`tests/test_outbound_policy.py`:
- `test_check_url_refuses`, parametrised on:
  - `http://127.0.0.1`, `http://localhost:8069`, `http://odoo.localhost`;
  - `http://10.1.2.3`, `http://192.168.0.1`, `http://169.254.169.254`;
  - `http://[::1]`, `http://[fe80::1]`, `http://[::ffff:10.0.0.1]`;
  - `http://0.0.0.0`, `http://224.0.0.1`.

  Each raises `InstanceUrlNotAllowed` with an empty policy.
- `test_check_url_invalid`: `ftp://odoo.example.com`, `https://` and `https:///path` raise `InstanceUrlInvalid`.
- `test_check_url_accepts`: `https://odoo.example.com`, `https://8.8.8.8` and `http://odoo.example.com:8069/odoo` pass.
- `test_allowlist`: with `OutboundPolicy.parse(" localhost , 10.0.0.0/8 ,")`, `http://localhost:8069` and `http://10.1.2.3` pass, and `http://192.168.0.1` is refused.

`tests/test_odoo_transport.py`:
- `test_blocks_private_literals`, parametrised on `http://127.0.0.1:9/`, `http://2130706433/` and `http://[::ffff:127.0.0.1]/`: `make_odoo_http_client(Settings(), OutboundPolicy()).get(url)` raises `httpx.ConnectError` whose message contains `"not allowed"`.
- `test_rejects_mixed_resolution`:
  - resolver returning `["93.184.216.34", "10.0.0.5"]` and a fake inner backend;
  - `connect_tcp("odoo.example.com", 443)` raises `httpcore.ConnectError`;
  - the inner backend was never called.
- `test_connects_to_checked_address`: with a resolver returning `["93.184.216.34"]`, the fake inner backend receives `("93.184.216.34", 443)`.
- `test_allowlisted_network_connects`: `OutboundPolicy.parse("127.0.0.0/8")` and host `127.0.0.1` reach the inner backend.
- `test_client_settings`: the client has `follow_redirects is False`, and its timeout equals `Settings().odoo_timeout_seconds`.

`tests/test_instance_url_api.py`:
- `test_private_url_refused_on_create_and_update`:
  - POST with `url="http://10.0.0.1"` gives 422, and `invalid_fields == [{"field": "url", "message": "Private, loopback, link-local, multicast and unspecified addresses are not allowed"}]`;
  - PATCH of an existing instance with the same URL gives 422, and the instance URL is unchanged.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_outbound_policy.py tests/test_odoo_transport.py tests/test_instance_url_api.py -v`
Expected: import errors on `domain.network` and `adapters.odoo.transport`.

- [ ] **Step 3: Implement the settings, the errors, `OutboundPolicy`, the transport, the lifespan wiring and the `InstanceService` check**

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`
Expected: all passed.

- [ ] **Step 5: Checkpoint commit (owner go-ahead only)**

`git commit -m "feat: block private addresses for outbound Odoo calls"`

---

### Task 3: Odoo errors and the XML-RPC adapter

**Files:**
- Create: `src/domain/odoo.py`
- Modify: `src/domain/errors.py`, `src/main.py` (`OdooError` handler)
- Modify: `src/adapters/odoo/transport.py` (`odoo_post`)
- Create: `src/adapters/odoo/xmlrpc.py`
- Test: `tests/test_odoo_xmlrpc.py`

**Interfaces:**
- Produces (`domain/odoo.py`), as in spec §5.2:
  ```python
  @dataclass(frozen=True)
  class OdooModelInfo:
      model: str
      name: str

  class OdooClient(Protocol):
      async def list_models(self) -> list[OdooModelInfo]: ...
      async def call(self, model: str, method: str, ids: list[int] | None,
                     params: dict[str, Any], context: dict[str, Any] | None) -> Any: ...

  class OdooClientFactory(Protocol):
      def for_instance(self, instance: Instance) -> OdooClient: ...
  ```
- Produces (`domain/errors.py`):
  - `class OdooError(DomainError)` with `gateway_status = 502`, a new family. `main.py` maps it to `exc.gateway_status` with `{"detail": exc.message}`. Lot 4 renders the same errors in the JSON-2 shape.
  - `OdooUnreachable(OdooError)`: message `"Odoo instance unreachable"`, overridden with the reason.
  - `OdooTimeout(OdooError)`: `gateway_status = 504`, message `"Odoo instance did not answer in time"`.
  - `OdooAuthFailed(OdooError)`: message `"Odoo rejected the instance credentials"` (spec §5.4).
  - `InstanceMisconfigured(OdooError)`: message `"The instance has no Odoo login: an admin must set it (required for XML-RPC)"`.
  - `OdooCallError(OdooError)`:
    - `__init__(self, status: int, name: str, message: str, arguments: list | None = None, context: dict | None = None)`;
    - `status` is Odoo's status, relayed as-is by Lot 4. On bearer-session routes the response is still `gateway_status` 502.
- Produces (`adapters/odoo/transport.py`): `async def odoo_post(http: httpx.AsyncClient, url: str, **kwargs) -> httpx.Response`, shared by both adapters:
  - `httpx.TimeoutException` → `OdooTimeout`;
  - any other `httpx.TransportError` → `OdooUnreachable(f"Cannot reach Odoo: {exc}")`;
  - a 3xx response → `OdooUnreachable(f"Odoo answered with a redirect (HTTP {status}): check the instance URL")`;
  - otherwise the response is returned as-is.
- Produces (`adapters/odoo/xmlrpc.py`):
  ```python
  class UidCache:
      async def get(self, instance: Instance, authenticate: Callable[[], Awaitable[int]]) -> int
      def invalidate(self, instance: Instance) -> None

  def fault_to_error(fault: xmlrpc.client.Fault) -> OdooError

  class XmlRpcOdooClient:            # implements OdooClient
      def __init__(self, instance: Instance, http: httpx.AsyncClient, uids: UidCache)
  ```
  - `UidCache`:
    - the cache key is `(instance.id, sha256 hex of url, odoo_db, odoo_login and api_key joined by "\0")`;
    - one `asyncio.Lock` per key, so concurrent first calls on an instance authenticate once and a slow instance never blocks another;
    - storing a `uid` drops the other entries of the same `instance.id`.
  - `fault_to_error`, the spec §8 mapping, isolated so Task 7 can adjust it:
    1. Take the class and message from the last line of `faultString` matching `^([\w.]+): (.*)$`.
    2. Failing that, take the class from `faultCode`: `2` → `odoo.exceptions.UserError`, `3` → `odoo.exceptions.AccessDenied`, `4` → `odoo.exceptions.AccessError`, and any other code → `"Fault"`. The message is the last non-empty line of `faultString`. **[plan's call]** The codes come from Odoo's `odoo/addons/base/controllers/rpc.py`, unverified: Task 7 checks them.
    3. Short class name `AccessDenied` → `OdooAuthFailed()`. Otherwise `OdooCallError`, with status `AccessError` 403, `MissingError` 404, `UserError` or `ValidationError` 422, anything else 500.
    4. The name is the dotted class as found, prefixed with `odoo.exceptions.` when it came from `faultCode`.

    The message is never the whole traceback.
  - `XmlRpcOdooClient` behaviour (spec §5.2, "XML-RPC adapter"):
    - `odoo_login is None` → `InstanceMisconfigured`, before any request;
    - RPC is a POST to `f"{url.rstrip('/')}/xmlrpc/2/{service}"`. The body is `xmlrpc.client.dumps(args, method, allow_none=True)` with `Content-Type: text/xml`;
    - a non-200 status → `OdooUnreachable(f"Unexpected answer from Odoo (HTTP {status})")`;
    - an undecodable body → `OdooUnreachable("Unexpected answer from Odoo (not XML-RPC)")`;
    - a `Fault` → `fault_to_error`;
    - `authenticate` returning anything but an `int` → `OdooAuthFailed`;
    - when `execute_kw` raises `OdooAuthFailed`: `invalidate`, authenticate again and retry **once**. A second failure propagates;
    - an `OverflowError` or `TypeError` from `dumps` → `OdooCallError(422, "apik_middleware.ValidationError", str(exc))`;
    - `list_models` maps rows to `OdooModelInfo(model=row["model"], name=row["name"] if isinstance(row["name"], str) else "")`.

- [ ] **Step 1: Write the failing tests** (`tests/test_odoo_xmlrpc.py`)

Use an `httpx.AsyncClient(transport=httpx.MockTransport(handler))`. The handler decodes the request with `xmlrpc.client.loads`, records `(path, method, params)` and answers with `xmlrpc.client.dumps((result,), methodresponse=True)` or with `dumps(Fault(...))`. Build `Instance(id=1, name="i", odoo_db="db", url="https://odoo.test/", api_type=ApiType.XMLRPC, api_key="key", odoo_login="bot")` directly.

- `test_list_models`:
  - `authenticate` on `/xmlrpc/2/common` gets params `("db", "bot", "key", {})` and returns `7`;
  - `execute_kw` on `/xmlrpc/2/object` gets `("db", 7, "key", "ir.model", "search_read", [[]], {"fields": ["model", "name"]})`;
  - the result is `[OdooModelInfo("res.partner", "Contact")]`.
- `test_call_arguments`:
  - `call("res.partner", "read", [1, 2], {"fields": ["name"]}, {"lang": "fr_FR"})` sends args `[[1, 2]]` and kwargs `{"fields": ["name"], "context": {"lang": "fr_FR"}}`;
  - with `ids=None` and `context=None`, it sends `[]` and `{"fields": ["name"]}`.
- `test_uid_is_cached`: two calls with a shared `UidCache` authenticate once.
- `test_concurrent_first_calls_authenticate_once`: `asyncio.gather` of 5 `list_models` gives 1 `authenticate`.
- `test_credential_change_reauthenticates`: the same instance with another `api_key` authenticates again (2 in total).
- `test_stale_uid_retried_once`: the first `execute_kw` returns `Fault(3, "Access Denied")`, the second succeeds. The result is returned and `authenticate` ran twice.
- `test_revoked_key_fails_after_one_retry`: `execute_kw` always gives `Fault(3, ...)`. The client raises `OdooAuthFailed` after exactly 2 `authenticate` and 2 `execute_kw`.
- `test_authenticate_false`: `authenticate` returns `False`, the client raises `OdooAuthFailed`.
- `test_missing_login`: with `odoo_login=None`, the client raises `InstanceMisconfigured` and the handler is never called.
- `test_transport_errors`:
  - a handler raising `httpx.ReadTimeout` gives `OdooTimeout`;
  - `httpx.ConnectError("boom")` gives `OdooUnreachable` with `"boom"` in its message;
  - a 302 response gives `OdooUnreachable` with `"redirect"` in its message.
- `test_unencodable_params`: `params={"limit": 2**40}` raises `OdooCallError` with `status == 422`.
- `test_fault_to_error`, parametrised:
  - `Fault(4, "You are not allowed to access 'Contact' (res.partner) records.")` → 403, `"odoo.exceptions.AccessError"`, message unchanged;
  - `Fault(2, "Record does not exist or has been deleted.")` → 422, `"odoo.exceptions.UserError"`;
  - `Fault(1, "Traceback (most recent call last):\n  File \"x\", line 1\nodoo.exceptions.MissingError: Record does not exist\n")` → 404, `"odoo.exceptions.MissingError"`, message `"Record does not exist"`;
  - `Fault(1, "Traceback (most recent call last):\nValueError: Invalid field 'foo' on model 'res.partner'\n")` → 500, `"ValueError"`, and `"Traceback" not in message`;
  - `Fault(3, "Access Denied")` → `OdooAuthFailed`.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_odoo_xmlrpc.py -v`
Expected: import errors on `domain.odoo` and `adapters.odoo.xmlrpc`.

- [ ] **Step 3: Implement the domain types, the errors and their handler, `odoo_post`, `UidCache`, `fault_to_error` and `XmlRpcOdooClient`**

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`
Expected: all passed.

- [ ] **Step 5: Checkpoint commit (owner go-ahead only)**

`git commit -m "feat: add the XML-RPC Odoo adapter over httpx"`

---

### Task 4: JSON-2 adapter, client factory and test fake

**Files:**
- Create: `src/adapters/odoo/json2.py`
- Modify: `src/adapters/odoo/__init__.py` (factory and DI provider)
- Modify: `src/main.py` (lifespan: `app.state.odoo_uid_cache = UidCache()`)
- Modify: `tests/conftest.py` (`FakeOdoo`, `fake_odoo` fixture, dependency override)
- Test: `tests/test_odoo_json2.py`

**Interfaces:**
- Consumes: Task 3's `OdooClient`, `OdooClientFactory`, errors, `odoo_post`, `UidCache`, `XmlRpcOdooClient`.
- Produces (`adapters/odoo/json2.py`): `class Json2OdooClient` (implements `OdooClient`), with `__init__(self, instance: Instance, http: httpx.AsyncClient)`. Spec §5.2, "JSON-2 adapter":
  - POST `f"{url.rstrip('/')}/json/2/{model}/{method}"` with headers `Authorization: bearer <api_key>`, `X-Odoo-Database: <odoo_db>` and `Content-Type: application/json`;
  - the body is `{**params}`, plus `"ids"` when `ids is not None` and `"context"` when `context is not None`;
  - `list_models` calls `ir.model/search_read` with `{"domain": [], "fields": ["model", "name"]}`;
  - 200 → the decoded JSON. A non-JSON body → `OdooUnreachable("Unexpected answer from Odoo (not JSON)")`;
  - 401 → `OdooAuthFailed` (spec §5.4);
  - any other status ≥ 400 whose body is a JSON object with `name` and `message` → `OdooCallError(status, name, message, arguments, context)`, **without `debug`**;
  - anything else → `OdooUnreachable(f"Unexpected answer from Odoo (HTTP {status})")`.
- Produces (`adapters/odoo/__init__.py`):
  ```python
  class HttpOdooClientFactory:            # implements OdooClientFactory
      def __init__(self, http: httpx.AsyncClient, uids: UidCache)
      def for_instance(self, instance: Instance) -> OdooClient   # XMLRPC -> XmlRpcOdooClient, JSON_2 -> Json2OdooClient

  def get_odoo_client_factory(request: Request) -> OdooClientFactory
      # HttpOdooClientFactory(app.state.odoo_http, app.state.odoo_uid_cache)
  ```
- Produces (`tests/conftest.py`), used by Task 5 tests:
  ```python
  class FakeOdoo:                         # an OdooClientFactory that is also the OdooClient
      models: list[OdooModelInfo]         # returned by list_models; default []
      error: OdooError | None             # raised by list_models when set; default None
      list_calls: int                     # number of list_models calls
      instances: list[Instance]           # every instance passed to for_instance
  ```
  - the `client` fixture sets `app.dependency_overrides[get_odoo_client_factory] = lambda: fake` once;
  - the `fake_odoo` fixture returns that object;
  - the autouse `empty_tables` fixture resets it to its defaults before each test.

- [ ] **Step 1: Write the failing tests** (`tests/test_odoo_json2.py`, with `httpx.MockTransport`)

- `test_request_shape`: `call("res.partner", "read", [1], {"fields": ["name"]}, {"lang": "fr_FR"})` sends
  - URL `https://odoo.test/json/2/res.partner/read`;
  - `authorization == "bearer key"` and `x-odoo-database == "db"`;
  - JSON body `{"fields": ["name"], "ids": [1], "context": {"lang": "fr_FR"}}`;
  - and returns the response's JSON.
- `test_ids_and_context_omitted`: with `ids=None` and `context=None`, neither key is in the body.
- `test_list_models`: body `{"domain": [], "fields": ["model", "name"]}`. The rows map to `OdooModelInfo`.
- `test_error_relayed_without_debug`:
  - a 422 with `{"name": "odoo.exceptions.ValidationError", "message": "bad", "arguments": ["bad"], "context": {}, "debug": "Traceback ..."}`;
  - gives `OdooCallError` with `status == 422`, that `name`, `message == "bad"` and `arguments == ["bad"]`;
  - `"Traceback"` is in none of its attributes.
- `test_401_is_auth_failed`.
- `test_non_json_answers`: a 200 with `text/html` and a 502 with `text/html` both raise `OdooUnreachable`.
- `test_factory_picks_adapter`: `HttpOdooClientFactory(...).for_instance(...)` returns an `XmlRpcOdooClient` for `ApiType.XMLRPC` and a `Json2OdooClient` for `ApiType.JSON_2`.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_odoo_json2.py -v`
Expected: import errors.

- [ ] **Step 3: Implement `Json2OdooClient`, the factory, the provider, the lifespan line and the conftest fake**

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`
Expected: all passed.

- [ ] **Step 5: Checkpoint commit (owner go-ahead only)**

`git commit -m "feat: add the JSON-2 Odoo adapter and the client factory"`

---

### Task 5: Model catalogue: sync, manual models, routes and sync triggers

**Files:**
- Create: `src/domain/catalogue.py`
- Modify: `src/domain/errors.py`
- Create: `src/adapters/sqlalchemy/catalogue.py`
- Create: `src/services/catalogue.py`
- Modify: `src/services/instance.py`, `src/services/__init__.py`
- Create: `src/schemas/instances/catalogue.py`
- Create: `src/routes/users/catalogue.py`; modify `src/main.py` (`include_router`)
- Test: `tests/test_catalogue_api.py`, `tests/test_catalogue_repository.py`

**Interfaces:**
- Consumes: `CatalogueEntryModel` (Task 1); `OdooClientFactory`, `OdooModelInfo`, `OdooError` (Task 3); `fake_odoo` (Task 4); `AccessService` (Lot 1).
- Produces (`domain/catalogue.py`):
  ```python
  class ModelSource(StrEnum): SYNC = "sync"; MANUAL = "manual"

  @dataclass
  class CatalogueEntry: id: int; instance_id: int; model: str; name: str | None; source: ModelSource; is_available: bool

  @dataclass
  class SyncResult: added: int; updated: int; unavailable: int; total: int; synced_at: datetime

  class CatalogueRepository(Protocol):
      async def list(self, instance_id: int) -> list[CatalogueEntry]          # ordered by model
      async def get(self, instance_id: int, entry_id: int) -> CatalogueEntry | None
      async def add_manual(self, instance_id: int, model: str, name: str | None) -> CatalogueEntry  # CatalogueModelExists
      async def delete(self, instance_id: int, entry_id: int) -> bool
      async def apply_sync(self, instance_id: int, models: list[OdooModelInfo], synced_at: datetime) -> SyncResult
      async def record_sync_error(self, instance_id: int, error: str) -> None  # models_sync_error only
      async def release_connection(self) -> None                               # commit: no connection idles in a transaction during an Odoo call
  ```
- Produces (`domain/errors.py`):
  - `CatalogueModelNotFound(NotFound)`: `"Model not found"`;
  - `CatalogueModelExists(Conflict)`: `field = "model"`, `"This model is already in the catalogue"`;
  - `SyncedModelNotDeletable(Conflict)`: `"Synchronised models cannot be deleted: they come back at the next sync"`.
- `apply_sync`, in one transaction (spec §5.2, "Sync"):
  1. `SELECT ... FOR UPDATE` on the instance row. This serialises concurrent syncs.
  2. Load the instance's entries by `model`, and de-duplicate the incoming list by `model` (last wins).
  3. An incoming model that does not exist is inserted as `sync` and available: `added += 1`.
  4. An incoming model that exists gets `name = info.name or None`, `source = sync` and `is_available = true`. If any of those changed: `updated += 1`.
  5. An existing `sync` entry that is not incoming and is still available is set unavailable: `unavailable += 1`. Manual entries are never touched.
  6. Set `models_synced_at = synced_at` and `models_sync_error = NULL`, then commit. `total` = the number of distinct incoming models.
- **[plan's call]** `models_synced_at` is the time of the last **successful** sync. A failure only sets `models_sync_error`, and the next success clears it. `total` counts the models Odoo returned.
- Produces (`services/catalogue.py`):
  ```python
  class CatalogueService:
      def __init__(self, access: AccessService, catalogue: CatalogueRepository, odoo: OdooClientFactory)
      async def list_models(self, user: User, instance_id: int) -> list[CatalogueEntry]          # access.instance
      async def sync(self, user: User, instance_id: int) -> SyncResult                          # access.admin_instance, then run_sync
      async def run_sync(self, instance: Instance) -> SyncResult                                # no access check
      async def add_model(self, user: User, instance_id: int, model: str, name: str | None) -> CatalogueEntry  # admin
      async def delete_model(self, user: User, instance_id: int, entry_id: int) -> None         # admin
  ```
  - `run_sync`:
    1. `release_connection()`;
    2. `odoo.for_instance(instance).list_models()`;
    3. on `OdooError`: `record_sync_error(instance.id, text)`, then re-raise. `text` is `exc.message`, or `f"{exc.name}: {exc.message}"` for an `OdooCallError`;
    4. on success: `apply_sync` with `datetime.now(UTC)`.
  - `delete_model`: an unknown entry raises `CatalogueModelNotFound`. A `sync` entry raises `SyncedModelNotDeletable`.
- Produces (`InstanceService`):
  - the constructor gains `catalogue: CatalogueService`;
  - `create_instance` runs `catalogue.run_sync(instance)` after the create;
  - `update_instance` runs it when `changes.as_dict()` has any key in `{"url", "odoo_db", "api_type", "odoo_login", "api_key"}`;
  - both catch `OdooError` (save is never blocked, spec §5.2) and return the instance re-read through `access.instance`, so the response carries the sync status.
- Produces (schemas):
  - `ModelCreate(RequestModel)`: `model: str = Field(pattern=r"^[a-z0-9_]+(\.[a-z0-9_]+)*$")`, `name: str | None = Field(default=None, min_length=1)`;
  - `ModelResponse`: `id`, `model`, `name`, `source`, `is_available`;
  - `SyncResponse`: `added`, `updated`, `unavailable`, `total`, `synced_at` (rendered in `APP_TIMEZONE`).
- Produces routes (`routes/users/catalogue.py`, prefix `/instances`, tag `models`), exactly as in spec §5.2:
  - `GET /{instance_id}/models` → `list[ModelResponse]`;
  - `POST /{instance_id}/models/sync` → `SyncResponse` (200);
  - `POST /{instance_id}/models` → 201 `ModelResponse`;
  - `DELETE /{instance_id}/models/{model_id}` → 204.

- [ ] **Step 1: Write the failing tests**

`tests/test_catalogue_api.py`. `P = OdooModelInfo("res.partner", "Contact")`, `S = OdooModelInfo("sale.order", "Sales Order")` and `C = OdooModelInfo("crm.lead", "Lead")`.

- `test_create_instance_syncs_models`:
  - with `fake_odoo.models = [S, P]`, the create response has `models_synced_at` not null and `models_sync_error` null;
  - `GET /models` returns `res.partner` then `sale.order`, both `source == "sync"` and `is_available`.
- `test_create_succeeds_when_sync_fails`:
  - with `fake_odoo.error = OdooUnreachable("Cannot reach Odoo: boom")`, the create gives 201;
  - `models_sync_error == "Cannot reach Odoo: boom"`, `models_synced_at` is null, and `GET /models` is `[]`.
- `test_sync_counts`:
  - start from `[P, S]`, then sync with `[OdooModelInfo("sale.order", "Orders"), C]`;
  - the result has `added == 1`, `updated == 1`, `unavailable == 1` and `total == 2`;
  - `res.partner` has `is_available is False`.
- `test_failed_sync_keeps_catalogue` (Review Focus 4):
  - after a successful sync, set `fake_odoo.error = OdooAuthFailed()`;
  - the sync route gives **502** with `detail == "Odoo rejected the instance credentials"`;
  - the catalogue and `models_synced_at` are unchanged, and `models_sync_error` holds the message;
  - with `fake_odoo.error = OdooTimeout()` the route gives **504**;
  - clearing the error and syncing again sets `models_sync_error` back to null.
- `test_manual_model_lifecycle` (Review Focus 5):
  - add `{"model": "x_custom.thing", "name": "Thing"}` and get 201 with `source == "manual"`;
  - a sync without it leaves it manual and available;
  - a sync returning it makes it `sync`;
  - a sync without it again makes it unavailable, and it is still listed.
- `test_add_manual_validation`: `"Res.Partner"` and `"res..partner"` give 422. A duplicate of an existing model gives 409 with `field == "model"`.
- `test_delete_rules`: deleting a manual model gives 204. A sync model gives 409. An unknown id gives 404.
- `test_member_reads_catalogue_only`:
  - a member gets 200 on `GET /models`, and 403 on sync, add and delete;
  - a stranger gets 404 on all four.
- `test_update_triggers_sync_only_on_connection_fields`:
  - PATCH `{"name": "x"}` leaves `fake_odoo.list_calls` unchanged;
  - PATCH `{"api_key": "k2"}` adds 1, and `fake_odoo.instances[-1].api_key == "k2"`.

`tests/test_catalogue_repository.py`:
- `test_concurrent_syncs` (Review Focus 3):
  - two sessions from `app.state.session_factory` and an empty catalogue;
  - `asyncio.gather` of two `apply_sync(i, [P, S, C], now)` raises nothing;
  - `list(i)` has exactly 3 entries.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_catalogue_api.py tests/test_catalogue_repository.py -v`
Expected: import errors on `domain.catalogue`, and 404s on the missing routes.

- [ ] **Step 3: Implement the domain, the repository, the service, the schemas, the router, the DI providers and the sync triggers**

`get_catalogue_service` follows the existing `get_*_service` pattern and uses `get_odoo_client_factory`. `get_instance_service` gains `get_catalogue_service`.

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`
Expected: all passed.

- [ ] **Step 5: Checkpoint commit (owner go-ahead only)**

`git commit -m "feat: per-instance model catalogue with Odoo sync and manual models"`

---

### Task 6: UI — Odoo login and Models panel

**Files:**
- Modify: `web/src/api/types.ts`, `web/src/api/instances.ts`
- Modify: `web/src/components/InstanceFormDialog.vue`
- Create: `web/src/components/ModelsPanel.vue`
- Modify: `web/src/views/InstanceDetailView.vue`

**Interfaces:**
- Consumes: Task 1 and Task 5 routes and payloads.
- Produces (types):
  - `Instance` gains `odoo_login?: string | null` (absent for members), `models_synced_at: string | null` and `models_sync_error: string | null`;
  - `InstanceCreate` gains `odoo_login?: string`;
  - `CatalogueModel { id: number; model: string; name: string | null; source: 'sync' | 'manual'; is_available: boolean }`;
  - `SyncResult { added: number; updated: number; unavailable: number; total: number; synced_at: string }`.
- Produces (`modelsApi` in `api/instances.ts`):
  - `list(instanceId)`;
  - `sync(instanceId)`: 502/504 carry `detail`;
  - `add(instanceId, body: { model: string; name?: string })`;
  - `remove(instanceId, modelId)`.
- Produces `ModelsPanel.vue`:
  - props `{ instanceId: number; isAdmin: boolean; syncedAt: string | null; syncError: string | null }`, and emits `synced` so the view reloads the instance;
  - renders a filtered DataTable:
    - one text filter on technical name and label;
    - paginated at 50 rows, since catalogues reach 800–1000 models;
    - columns: technical name, label, source Tag, status;
  - unavailable rows are greyed with an "unavailable" Tag;
  - the last sync time is shown with `formatDateTime`, and the last error in a `Message` with severity `warn`;
  - admin only: a "Synchronise" button (loading state; the result counts go to `notify`), "Add model" (a dialog with technical name and optional label, validated with the same pattern as the API), and delete on manual rows, behind `confirmAction`.
  - The key count in the delete confirmation (spec §5.2) comes with Lot 3, when key rights exist.

- [ ] **Step 1: Types, `modelsApi` and `InstanceFormDialog`**

- The form gets an "Odoo login" `InputText`, shown and required only when `api_type === 'xmlrpc'`.
- In `changes()`, `odoo_login` is sent when it changed, and **always** when `api_type` switches to `xmlrpc`, since the API requires it in the same body (Task 1).
- At creation it is sent only for `xmlrpc`.

- [ ] **Step 2: `ModelsPanel.vue`, wired into `InstanceDetailView.vue` for both roles**

Place it between the instance panel and the apps panel. Pass `isAdmin`, `instance.models_synced_at` and `instance.models_sync_error`. On `synced`, reload the instance.

- [ ] **Step 3: Verify**

Run: `npm run type-check && npm run lint && npm run build-only` (from `web/`)
Expected: no errors.

Then run `./dev.sh` with `APP_ODOO_ALLOWED_HOSTS` covering a local Odoo, and check in the browser:
- creating an instance shows its models;
- "Synchronise" updates them;
- a manual model can be added and deleted;
- a member sees the table without any admin button.

- [ ] **Step 4: Checkpoint commit (owner go-ahead only)** — the UI folder is not a git repository: skip unless the owner says otherwise.

---

### Task 7: Verify against real Odoo instances (spec §8)

**Files:**
- Modify (if observations differ): `src/adapters/odoo/xmlrpc.py` (`fault_to_error`), `tests/test_odoo_xmlrpc.py` (its table)
- Modify: `docs/2026-11-13-odoo-adapters-key-rights-design.md` §8 (record what was observed)

Needs one Odoo ≤ 18 (XML-RPC) and one Odoo 19 (JSON-2) reachable from the backend, for example local sandboxes from `/odoo-tools:deploy-local`, with the backend's `APP_ODOO_ALLOWED_HOSTS` covering them. TODO: which instances to use is the owner's choice; if none is available, this task stays open and Lot 4 must not start.

- [ ] **Step 1: Sync works on both versions**

Create one instance per API type in the UI, with an Odoo user that has minimal rights.
Expected: `models_sync_error` is null and the catalogue lists `res.partner`. This checks the §8 item "the instance's Odoo user can `search_read` `ir.model`".

- [ ] **Step 2: Observe real errors**

With a throwaway script in the session scratchpad, not committed, calling `XmlRpcOdooClient` and `Json2OdooClient` directly, trigger on each instance:
- `read` of a missing id (MissingError);
- `write` on a model the Odoo user cannot write (AccessError);
- `create` of `res.partner` with no `name` (ValidationError or UserError);
- an unknown method;
- a wrong Odoo API key.

Record for XML-RPC each `faultCode` and the first line of `faultString`, and for JSON-2 each HTTP status and `name`.

- [ ] **Step 3: Align `fault_to_error` with the observations**

If the observed codes or classes differ from Task 3's table, update the parametrised cases of `test_fault_to_error` first, then the function.
Run: `uv run pytest tests/test_odoo_xmlrpc.py -v`
Expected: all passed.

- [ ] **Step 4: Record the observations in spec §8**, one line per case and per version.

- [ ] **Step 5: Checkpoint commit (owner go-ahead only)**

`git commit -m "fix: align XML-RPC fault mapping with observed Odoo errors"`
