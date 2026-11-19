# Lot 1 — Roles and app members — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Instance admins can add existing users as instance admins or app members. Every user-side route enforces the admin/member visibility rules.

**Architecture:** The existing `instance_users` link table is the admin relation. A new `app_users` table holds app members. One `AccessService` resolves "what is this user to this instance or app" and is used by every service. Member management gets its own service and router. Tests are API-level (httpx against the ASGI app) on a dedicated test database.

**Tech Stack:** FastAPI, SQLAlchemy 2 async + psycopg, Alembic, pytest + pytest-asyncio + httpx (new dev deps). UI: Vue 3 + PrimeVue (Aura), TypeScript.

**Spec:** `/home/lma/sandbox/apik-middleware-project/docs/2026-11-13-odoo-adapters-key-rights-design.md`, §5.1 (read it alongside this plan).

## Global Constraints

- Backend root: `/home/lma/sandbox/apik-middleware-project/backend`. Sources in `src/` (import roots: `domain`, `adapters`, `services`, `routes`, `schemas`, `config`).
- Follow the existing hexagonal layout: dataclasses and repository Protocols in `domain/`, SQLAlchemy in `adapters/sqlalchemy/`, logic in `services/`, FastAPI in `routes/`, Pydantic in `schemas/`.
- Errors are domain exceptions mapped in `src/main.py`: `Unauthorized` 401, `Forbidden` 403, `NotFound` 404, `Conflict` 409. Body: `{"detail": ...}`.
- **Unrelated user → 404, never 403. Related but insufficient role → 403.**
- Request bodies reject unknown fields: use `schemas.common.RequestModel`.
- All code, comments and identifiers in English.
- **Do not `git commit` unless the owner has asked for it.** The repository holds a lot of uncommitted owner work. Commit steps below are checkpoints: run them only with the owner's go-ahead.
- UI root: `/home/lma/sandbox/apik-middleware-project/client`. The PrimeVue 4 port is done (Element Plus removed). Build on the ported screens and their helpers: `src/utils/feedback.ts` (`notify`, `confirmAction`), `src/composables/useValidation.ts` (form rules), `src/components/PageHeader.vue` (breadcrumb, title, actions), `src/components/EmptyState.vue`, and the `.panel` / `.panel-header` / `.count` / `.name-cell` / `.hide-sm` classes of `src/assets/main.css`. Styles must use the `--app-*` and `--p-*` tokens so that dark mode keeps working. The sidebar lists every reachable app from `src/stores/workspace.ts`: call `useWorkspaceStore().refresh()` after any change to an instance or an app, or to the user's access to them.

## Review Focus

1. **Two admins removing each other at the same time** must never leave an instance with zero admins: the last-admin check takes a row lock on the instance. Test: Task 3.
2. **An identifier that is one user's username and another user's email** resolves to the username match. Test: Task 3.
3. **A user who is admin and also member of some apps** is seen as `admin` everywhere, sees every app, and is listed once. Test: Task 4.
4. **A member of two apps of one instance** sees the instance once (`role: "member"`) and exactly those two apps. Test: Task 4.
5. **A member whose last app is deleted** loses the instance: 404 on `GET /instances/{id}`, and it disappears from `GET /instances`. Test: Task 4.

---

### Task 1: Test infrastructure

**Files:**
- Modify: `pyproject.toml` (dev deps, pytest config)
- Create: `tests/conftest.py`
- Create: `tests/test_smoke.py`

**Interfaces:**
- Produces fixtures, used by every later test:
  - `client: httpx.AsyncClient`, bound to the app with its lifespan running;
  - `make_user(username: str, email: str | None = None) -> AuthUser`, where `AuthUser` is a dataclass `(id: int, username: str, email: str, headers: dict[str, str])` and `headers` is `{"Authorization": "Bearer <token>"}`; the email defaults to `f"{username}@test.io"`;
  - `make_instance(owner: AuthUser, name: str = "inst") -> dict` (the JSON of `POST /instances`, `api_type="json-2"`);
  - `make_app(owner: AuthUser, instance_id: int, name: str = "app") -> dict`.
- Each test starts with empty tables.

- [ ] **Step 1: Add the dev dependencies**

Run: `uv add --dev pytest pytest-asyncio httpx`
Expected: `pyproject.toml` gains a `[dependency-groups] dev` list with the three packages.

- [ ] **Step 2: Add the pytest config to `pyproject.toml`**

```toml
[tool.pytest.ini_options]
pythonpath = ["src"]
testpaths = ["tests"]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "session"
asyncio_default_test_loop_scope = "session"
```

- [ ] **Step 3: Write `tests/conftest.py`**

Its behaviour is not determined by signatures, so here it is in order:

1. **Before any app import**, set:
   - `APP_ENV=dev`, so `/run/secrets` is skipped;
   - `APP_LOGIN_RESPONSE_TIME_MS=0`, so each login does not take 500 ms;
   - `APP_DB_NAME=f"{Settings().db_name}_test"`.

   Credentials still come from `api/.env`, which must not be read or printed by the agent: `Settings()` loads it.
2. Session fixture:
   - connect with `psycopg.connect(...)` to the `postgres` maintenance database, using the same host, port, user and password, with `autocommit=True`;
   - run `CREATE DATABASE <name>_test` if it is not in `pg_database`;
   - run the migrations with `cli._run_migrations()`.
3. Session fixture `client`:
   - `async with app.router.lifespan_context(app):`
   - then `httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")`.
4. Autouse function fixture: after each test, run
   `TRUNCATE users, user_sessions, instances, instance_users, apps, api_keys RESTART IDENTITY CASCADE`
   through `app.state.session_factory`. Task 2 adds `app_users` to this list.
5. Helpers:
   - `make_user` calls `POST /auth/signup` with the email and password `"pw"`, then `POST /auth/login`;
   - `make_instance` sends `{"name", "odoo_db": "db", "url": "https://odoo.test", "api_type": "json-2", "api_key": "k"}`;
   - `make_app` sends `{"name"}`.

- [ ] **Step 4: Write the smoke test**

```python
async def test_owner_sees_created_instance_and_app(client, make_user, make_instance, make_app):
    alice = await make_user("alice")
    inst = await make_instance(alice)
    app = await make_app(alice, inst["id"])
    r = await client.get(f"/instances/{inst['id']}/apps", headers=alice.headers)
    assert r.status_code == 200
    assert [a["id"] for a in r.json()] == [app["id"]]

async def test_stranger_gets_404(client, make_user, make_instance):
    alice, bob = await make_user("alice"), await make_user("bob")
    inst = await make_instance(alice)
    r = await client.get(f"/instances/{inst['id']}", headers=bob.headers)
    assert r.status_code == 404
```

- [ ] **Step 5: Run the tests**

Run: `uv run pytest -v`
Expected: 2 passed. The dev database container must be running: `./dev.sh` starts it, or `docker compose -p apik-middelware up -d --wait db` from `api/`.

- [ ] **Step 6: Checkpoint commit (owner go-ahead only)**

```bash
git add pyproject.toml uv.lock tests/
git commit -m "test: add pytest infrastructure with a dedicated test database"
```

---

### Task 2: `app_users` table and membership repositories

**Files:**
- Modify: `src/adapters/sqlalchemy/models/app.py` (add the `app_users` Table)
- Create: `migrations/versions/2026_11_14_1000-<rev>_create_app_users.py` (down_revision `e6b0a4c8d3f2`)
- Create: `src/domain/access.py`
- Modify: `src/domain/instance.py`, `src/domain/app.py` (Protocols)
- Modify: `src/adapters/sqlalchemy/instance.py` (both repositories)
- Modify: `src/domain/errors.py`
- Modify: `tests/conftest.py` (add `app_users` to TRUNCATE)
- Test: `tests/test_membership_repository.py`

**Interfaces:**
- Produces (`src/domain/access.py`):
  ```python
  class Role(StrEnum):
      ADMIN = "admin"
      MEMBER = "member"
  ```
- Produces (`InstanceRepository`, new methods; the existing `get_for_user` and `list_for_user` stay unchanged and keep meaning "admin of"):
  - `get_visible(instance_id: int, user_id: int) -> tuple[Instance, Role] | None`: admin if linked in `instance_users`, else member if in `app_users` for an app of that instance, else `None`;
  - `list_visible(user_id: int) -> list[tuple[Instance, Role]]`: ordered by instance id, each instance once;
  - `list_admins(instance_id: int) -> list[User]`, ordered by user id;
  - `add_admin(instance_id: int, user_id: int) -> bool`: `False` if already admin;
  - `remove_admin(instance_id: int, user_id: int) -> bool`: `False` if not admin. Raises `LastInstanceAdmin` if they are the only admin. Locks the instance row (`SELECT ... FOR UPDATE`) before counting.
- Produces (`AppRepository`, new methods):
  - `list_for_member(instance_id: int, user_id: int) -> list[App]`;
  - `is_member(app_id: int, user_id: int) -> bool`;
  - `list_members(app_id: int) -> list[User]`;
  - `add_member(app_id: int, user_id: int) -> bool`: `False` if already a member;
  - `remove_member(app_id: int, user_id: int) -> bool`.
- Produces (`domain/errors.py`):
  - `NotInstanceAdmin(Forbidden)`, message `"Instance admin rights required"`;
  - `LastInstanceAdmin(Conflict)`, message `"An instance must keep at least one admin"`;
  - `AlreadyInstanceAdmin(Conflict)`, `field = "user"`, message `"User is already an admin of this instance"`;
  - `AlreadyAppMember(Conflict)`, `field = "user"`, message `"User is already a member of this app"`.

`app_users` columns, as in spec §5.1:
- `app_id`: FK `apps.id`, `ON DELETE CASCADE`;
- `user_id`: FK `users.id`, `ON DELETE CASCADE`, `index=True`;
- primary key `(app_id, user_id)`.

The migration creates exactly this. Constraint names follow `NAMING_CONVENTION`.

- [ ] **Step 1: Write the failing repository tests**

`tests/test_membership_repository.py` uses `SqlInstanceRepository` and `SqlAppRepository` on a session from `app.state.session_factory`, with users, instances and apps created through the fixtures. Tests:

- `test_get_visible_roles`:
  - owner → `Role.ADMIN`;
  - user added with `add_member` to one app → `Role.MEMBER`;
  - stranger → `None`.
- `test_admin_who_is_also_member_is_admin`: `get_visible` gives `Role.ADMIN`, and `list_visible` returns that instance once.
- `test_add_admin_twice_returns_false` and `test_add_member_twice_returns_false`.
- `test_remove_last_admin_raises`: `pytest.raises(LastInstanceAdmin)`.
- `test_concurrent_admin_removals_keep_one_admin`:
  - two admins A and B;
  - in two separate sessions, `asyncio.gather(repo1.remove_admin(i, A), repo2.remove_admin(i, B))`;
  - exactly one succeeds, the other raises `LastInstanceAdmin`;
  - `list_admins` has length 1.
- `test_member_rows_cascade_on_app_delete`: after `SqlAppRepository.delete`, `get_visible` for the former member is `None`.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_membership_repository.py -v`
Expected: errors on the missing `domain.access` import.

- [ ] **Step 3: Implement the Table, the migration, `Role`, the errors and the repository methods**

- `get_visible` and `list_visible`: one query each. Left-join `instance_users` filtered on the user, plus an `EXISTS` on `app_users` joined to `apps`. Role is admin when the `instance_users` row exists.
- `remove_admin`:
  1. `select(InstanceModel.id).where(id == instance_id).with_for_update()`;
  2. count the admins;
  3. delete the row;
  4. commit, all in one transaction.

- [ ] **Step 4: Apply the migration and run the tests**

Run: `uv run alembic upgrade head && uv run pytest -v`
Expected: all passed. Running `alembic upgrade head` here updates the dev DB. The test DB is migrated by the session fixture.

- [ ] **Step 5: Checkpoint commit (owner go-ahead only)**

`git commit -m "feat: add app_users table and membership repository methods"`

---

### Task 3: Member management service and routes

**Files:**
- Create: `src/services/access.py`
- Create: `src/services/members.py`
- Create: `src/schemas/instances/member.py`
- Create: `src/routes/users/members.py`
- Modify: `src/services/__init__.py` (DI providers)
- Modify: `src/main.py` (`include_router`)
- Test: `tests/test_members_api.py`

**Interfaces:**
- Consumes: Task 2 repository methods, `Role`, errors; `UserRepository.get_by_username`, `get_by_email`.
- Produces (`services/access.py`), reused by Task 4 and by Lots 2 to 4:
  ```python
  class AccessService:
      def __init__(self, instances: InstanceRepository, apps: AppRepository): ...
      async def instance(self, user: User, instance_id: int) -> tuple[Instance, Role]  # InstanceNotFound if not visible
      async def admin_instance(self, user: User, instance_id: int) -> Instance          # + NotInstanceAdmin if member
      async def app(self, user: User, instance_id: int, app_id: int) -> tuple[App, Role] # AppNotFound unless admin of the instance or member of the app
  ```
- Produces (`services/members.py`):
  ```python
  class MemberService:
      def __init__(self, access: AccessService, instances: InstanceRepository,
                   apps: AppRepository, users: UserRepository): ...
      async def list_admins(self, user: User, instance_id: int) -> list[User]
      async def add_admin(self, user: User, instance_id: int, identifier: str) -> User
      async def remove_admin(self, user: User, instance_id: int, target_id: int) -> None
      async def list_app_members(self, user: User, instance_id: int, app_id: int) -> list[User]
      async def add_app_member(self, user: User, instance_id: int, app_id: int, identifier: str) -> User
      async def remove_app_member(self, user: User, instance_id: int, app_id: int, target_id: int) -> None
  ```
  - Every method first calls `access.admin_instance`. App methods then check that the app belongs to the instance (`AppNotFound`).
  - `identifier`: `get_by_username` first, then `get_by_email`; `UserNotFound` if neither matches.
  - Adding an existing admin or member raises `AlreadyInstanceAdmin` / `AlreadyAppMember`.
  - Removing a non-admin or non-member raises `UserNotFound`.
- Produces (`schemas/instances/member.py`): `MemberAdd(RequestModel): user: str = Field(min_length=1)`; `MemberResponse(BaseModel): id: int; username: str; email: str`.
- Produces routes (`routes/users/members.py`, prefix `/instances`, tag `members`), exactly as in spec §5.1:
  - `GET`, `POST` (201) `/{instance_id}/admins`;
  - `DELETE /{instance_id}/admins/{user_id}` (204);
  - `GET`, `POST` (201) `/{instance_id}/apps/{app_id}/members`;
  - `DELETE /{instance_id}/apps/{app_id}/members/{user_id}` (204).

- [ ] **Step 1: Write the failing API tests** (`tests/test_members_api.py`)

- `test_admin_adds_admin_by_username`: POST `{"user": "bob"}` gives 201 with Bob's `id`, `username`, `email`. GET lists alice and bob.
- `test_admin_adds_member_by_email`: POST `{"user": "bob@test.io"}` on app members gives 201.
- `test_username_match_wins_over_email`:
  - create `make_user("carol@test.io", email="c1@test.io")` and `make_user("dave", email="carol@test.io")`;
  - POST `{"user": "carol@test.io"}` returns the first user's `id`, the one whose **username** matches.
- `test_unknown_user_404`: 404, `detail == "User not found"`.
- `test_duplicate_admin_409` and `test_duplicate_member_409`.
- `test_remove_last_admin_409`: Alice alone, DELETE herself gives 409.
- `test_admin_can_remove_self_when_another_admin_remains`: 204, and Alice then gets 404 on the instance.
- `test_member_cannot_manage_members`: a member calling `GET /admins` or `POST /apps/{id}/members` gets 403 `"Instance admin rights required"`.
- `test_stranger_gets_404_on_member_routes`.
- `test_unknown_field_rejected`: POST `{"user": "bob", "role": "x"}` gives 422.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_members_api.py -v`
Expected: 404s on the missing routes.

- [ ] **Step 3: Implement `AccessService`, `MemberService`, the schemas, the router and the DI providers**

Add `get_access_service` and `get_member_service` in `services/__init__.py`, following the existing `get_*_service` pattern.

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`
Expected: all passed.

- [ ] **Step 5: Checkpoint commit (owner go-ahead only)**

`git commit -m "feat: manage instance admins and app members"`

---

### Task 4: Role-aware visibility on existing routes

**Files:**
- Modify: `src/services/instance.py` (InstanceService, AppService)
- Modify: `src/services/api_key.py` (ApiKeyService)
- Modify: `src/services/__init__.py` (inject `AccessService`)
- Modify: `src/schemas/instances/instance.py` (`InstanceResponse.role`)
- Modify: `src/routes/users/instances.py`
- Modify: `src/domain/app.py`, `src/adapters/sqlalchemy/instance.py` (`AppRepository.list_visible`)
- Create: `src/routes/users/apps.py` (`GET /apps`), and `src/main.py` (`include_router`)
- Test: `tests/test_visibility_api.py`

**Interfaces:**
- Consumes: `AccessService` (Task 3), `Role`, `InstanceRepository.list_visible`, `AppRepository.list_for_member`.
- Produces:
  - `InstanceResponse` gains `role: Role`. Routes that create or update an instance return `role: "admin"`.
  - `GET /apps` → `list[AppResponse]`: every app the user can see, across all instances, in one query. It replaces the UI's one-call-per-instance fan-out (sidebar quick access, `web/src/stores/workspace.ts`). Order: `instance_id`, then `name`. No duplicates when a user is both admin and member.

Rules, from spec §5.1:

| Route | Who may call it |
|---|---|
| `GET /instances` | `list_visible` |
| `GET /instances/{id}` | `access.instance` |
| `PATCH`, `DELETE /instances/{id}` | `access.admin_instance` |
| `GET /instances/{id}/apps` | all apps if admin, `list_for_member` if member |
| `GET /instances/{id}/apps/{app_id}` | `access.app` |
| `POST /apps`, `PATCH` and `DELETE /apps/{app_id}` | `access.admin_instance` |
| api-keys list, create, revoke | `access.app` |
| `GET /apps` (all instances) | `AppRepository.list_visible`: all apps of the admin's instances, plus the member's own apps |

- [ ] **Step 1: Write the failing tests** (`tests/test_visibility_api.py`)

Setup: Alice owns an instance with apps A1, A2, A3. Bob is a member of A1 and A2. Carol is a stranger.

- `test_member_lists_instance_with_member_role`: Bob's `GET /instances` gives one item with `role == "member"`.
- `test_admin_role_on_owned_instance`: Alice gets `role == "admin"`; the create response also has `role == "admin"`.
- `test_member_sees_only_his_apps`: Bob's `GET /apps` returns exactly ids `{A1, A2}`.
- `test_member_cannot_see_other_app`: Bob's `GET /apps/{A3}` gives 404.
- `test_admin_also_member_sees_all_apps`:
  - add Alice as a member of A1;
  - Alice's `GET /apps` returns three apps;
  - `GET /instances` returns one item with `role == "admin"`.
- `test_member_forbidden_on_admin_actions`: Bob gets **403** on `PATCH /instances/{id}`, `DELETE /instances/{id}`, `POST /apps`, `PATCH /apps/{A1}` and `DELETE /apps/{A1}`.
- `test_stranger_404_everywhere`: Carol gets 404 on the instance GET and PATCH, on app GET, and on key list.
- `test_member_manages_keys_of_his_app`: Bob can create, list and revoke keys on A1 (201 / 200 / 204), and gets 404 listing keys of A3.
- `test_list_all_visible_apps` (`GET /apps`):
  - Alice gets A1, A2 and A3; Bob gets exactly `{A1, A2}`; Carol gets `[]`;
  - with Alice also a member of A1, she still gets three apps (no duplicate).
- `test_member_loses_instance_when_last_app_deleted`:
  - Alice removes Bob from A2 and deletes A1;
  - Bob's `GET /instances` is `[]`;
  - Bob's `GET /instances/{id}` gives 404.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_visibility_api.py -v`
Expected: failures. Bob gets 404s, and there is no `role` field.

- [ ] **Step 3: Refactor the services onto `AccessService`**

Remove the private `_check_instance_access` and `_get_app` helpers, which now duplicate `AccessService`. `get_instance_service`, `get_app_service` and `get_api_key_service` get `AccessService` injected.

Add `AppRepository.list_visible(user_id)`: one SELECT on `apps`, keeping the apps whose instance is linked to the user in `instance_users` (admin), or that are linked to the user in `app_users` (member), without duplicates. Expose it as `AppService.list_visible_apps(user)` and as `GET /apps` in a new router `src/routes/users/apps.py` (prefix `/apps`, bearer session like `/instances`). It is unrelated to the API-key route `GET /app/me`.

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`
Expected: all passed. That includes Task 1's smoke tests and Task 3's member tests.

- [ ] **Step 5: Checkpoint commit (owner go-ahead only)**

`git commit -m "feat: enforce admin/member visibility on instance, app and key routes"`

---

### Task 5: UI — roles and members

**Files:**
- Modify: `web/src/api/types.ts` (`Instance.role: 'admin' | 'member'`, `Member`)
- Modify: `web/src/api/instances.ts` (`membersApi`, `appsApi.listAll`)
- Modify: `web/src/stores/workspace.ts` (use `GET /apps`)
- Create: `web/src/components/MembersPanel.vue`
- Modify: `web/src/views/InstancesView.vue`, `InstanceDetailView.vue`, `AppDetailView.vue`

**Interfaces:**
- Consumes: Task 3 and 4 routes and payloads.
- Produces:
  - `membersApi.listAdmins(instanceId)`, `addAdmin(instanceId, user: string)`, `removeAdmin(instanceId, userId)`;
  - `membersApi.listAppMembers(instanceId, appId)`, `addAppMember(instanceId, appId, user: string)`, `removeAppMember(instanceId, appId, userId)`;
  - `MembersPanel.vue` with props `{ title: string; load: () => Promise<Member[]>; add: (user: string) => Promise<Member>; remove: (userId: number) => Promise<void>; currentUserId: number }`. It renders a DataTable (username, email, remove button), one "Username or email" input with an "Add" button, and a confirmation before removal.

- [ ] **Step 1: Add the types and API functions, then `MembersPanel.vue`, using the ported screens' components and `notify` / `confirmAction`**

- [ ] **Step 2: Wire the views**

- `InstancesView`: a "Role" column with a Tag (Admin / Member). Edit and Delete are hidden when `role === 'member'`.
- `InstanceDetailView`, when `role === 'admin'`:
  - an "Admins" `MembersPanel`;
  - Edit, Delete and "New app" are shown only to admins;
  - per-app Edit and Delete are hidden for members.
- `AppDetailView`: an "App members" `MembersPanel` shown only to admins; the active switch is disabled for members. The instance role comes from `instancesApi.get`.
- `stores/workspace.ts`: replace the per-instance `appsApi.list` fan-out with `Promise.all([instancesApi.list(), appsApi.listAll()])`, grouping apps by `instance_id`. Keep the grouping, sorting and `reset()` generation guard. Instances with no visible app are still counted (sidebar badge).

- [ ] **Step 3: Verify**

Run: `npm run type-check && npm run lint && npm run build-only`
Expected: no errors.

Then run `./dev.sh` and check in the browser:
- admin Alice adds Bob as a member of one app;
- Bob, signed in, sees the instance tagged Member, only that app, and no admin buttons.

- [ ] **Step 4: Checkpoint commit (owner go-ahead only)** — the UI folder is not a git repository: skip unless the owner says otherwise.
