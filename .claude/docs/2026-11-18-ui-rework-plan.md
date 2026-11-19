# UI rework — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a full-width UI, with three changes on top:
- a global Langfuse-style Logs page: a filter bar, KPIs and a chart, a table, and a docked detail panel;
- an instance page built on a sub-navigation instead of tabs, with clear Models and Access sections;
- the Docs entry moved to the bottom of the sidebar.

**Architecture:**
- **Backend.** The per-instance log routes give way to global `/logs` routes. One visibility scope is built once per request from the user's roles. A `/logs/stats` aggregate route is added.
- **Client.** The instance page becomes a layout with child routes. The Logs page is a new view with a PrimeVue `Splitter`, an in-house JSON tree and an in-house SVG bar chart.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, PostgreSQL ≥ 13, pytest; Vue 3, PrimeVue 4, vue-router, Vite.

**Spec:** `docs/2026-11-18-ui-rework-design.md`, which builds on `docs/2026-11-13-odoo-adapters-key-rights-design.md` §5.1, §5.3, §5.5 and §5.6.

**Branch:** `feat/ui-rework`, created from `main` @ 85a0e2e.

## Global Constraints

**Workspace**
- Backend root: `/home/lma/sandbox/apik-middleware-project/backend`. It is a git repository, and its import roots are `domain`, `adapters`, `services`, `routes` and `schemas` under `src/`.
- Client root: `/home/lma/sandbox/apik-middleware-project/client`. It is **not** a git repository.
  - Never commit it and never run `git init` in it.
  - Verify with `npm run type-check; echo exit=$?`, `npm run lint; echo exit=$?` and `npm run build-only; echo exit=$?`. All three must exit 0.
  - `npm run lint` auto-fixes; report any file it touched outside your own.

**Backend**
- The layout is hexagonal: `domain/` holds dataclasses and Protocols, `adapters/sqlalchemy/` the implementations, `services/` the logic, `routes/` FastAPI, and `schemas/` Pydantic.
- Error shapes are mapped in `src/main.py`:
  - 401, 403 and 404 return `{"detail"}`;
  - 422 returns `{"detail": "Missing or invalid fields", "missing_fields", "invalid_fields"}`.
- An unrelated user gets 404, never 403.
- Visibility follows §5.5 "Who sees what" and must not change:
  - an instance admin sees all of that instance's entries;
  - an app member sees only the entries of their apps;
  - request and response bodies go only to admins of the entry's instance.
- Bodies and keys never go to the server log.
- Exact values:
  - page size 50;
  - count cap 10 000, shown as "10 000+";
  - stats only when `to - from` is 31 days or less, otherwise 422;
  - stats bucket is `hour` up to 48 h, `day` above;
  - default UI period is the last 24 h.
- Tests use `uv run pytest -v` from `api/` and touch no network. The Postgres container is running; if it is not, run `docker compose up -d` from `api/`. The test database persists across sessions, and each test truncates its tables.
- Commit on `feat/ui-rework` only. Never push and never switch branches. Stage only your own files, by name, and never `.gitignore`, `docker-compose.yml` or `uv.lock`. End each commit message with your harness's `Co-Authored-By` line.
- Never read or print `api/.env` or any `keys-*.txt` file.

**Client**
- Use only the `--app-*` and `--p-*` tokens.
- Use `notify`, `notifyError`, `confirmAction` and `formatDateTime`.
- No new dependency: no `chart.js`, no JSON viewer library. PrimeVue's `Splitter` is already available.
- Text is rendered through interpolation, never `v-html`.
- UI copy is in English, with the exact strings of the design where it gives them.

## Review Focus

1. **Crossing visibility.** A member who asks for another instance's or app's entries, through `instance_id`, `app_id`, a cursor or a log id, gets an empty result or a 404, and never a body. Tested in Task 1.
2. **No visible instance.** A user with no visible instance gets empty pages, a zero count and zeroed stats, never "everything". Tested in Tasks 1 and 2.
3. **Long ranges.** A range over 31 days gives 422 on stats only. The list and the export keep working for that range. Tested in Task 2.
4. **Deep links.** A shared `/logs?…&log=<id>`, or an old `/instances/<id>?tab=logs|admins|details|models` URL, lands on the right place. A log id the user cannot see shows a "not found" panel, without breaking the page. Covered in Tasks 3 and 6, plus the controller's browser check in Task 8.
5. **Narrow screens.** Below 1100 px of content width, the detail panel replaces the table, with a back arrow, and the instance sub-navigation becomes a horizontal row below 900 px. Covered in Tasks 3 and 6, plus Task 8.

---

### Task 1: Global logs routes and visibility scope (backend)

**Files:**
- Modify:
  - `src/domain/call_log.py`
  - `src/adapters/sqlalchemy/call_log.py`
  - `src/services/call_logs.py`
  - `src/routes/users/logs.py`
  - `src/schemas/instances/call_log.py`
  - `src/main.py`, only if the router prefix changes
- Test: rewrite `tests/test_logs_api.py` against the new routes, and keep every existing case.

**Interfaces:**
- **Visibility scope** (`domain/call_log.py`):
  ```python
  @dataclass(frozen=True)
  class LogScope:
      admin_instance_ids: frozenset[int]   # instances where the user is admin
      member_app_ids: frozenset[int]       # apps the user is a member of, on instances where they are not admin
      def is_empty(self) -> bool: ...
  ```
- **Filters.** `LogFilters` loses `instance_id` and `app_ids`. It gains `scope: LogScope` and `instance_ids: list[int] | None = None`. The other fields stay: `date_from`, `date_to`, `app_id`, `api_key_id`, `model`, `method`, `outcome`, `status` and `q`.
- **Entry.** `CallLogEntry` gains `instance_name: str`, filled by joining `instances`.
- **Repository.**
  - `search(filters, cursor, limit=PAGE_SIZE) -> LogPage` keeps its signature.
  - `get(log_id: int) -> CallLogEntry | None` drops the `instance_id` argument, and the service checks visibility instead.
  - `stream(filters)` keeps its signature.
- **The predicate is always applied:**
  ```
  (instance_id = ANY(:admin_instance_ids) OR app_id = ANY(:member_app_ids))
  ```
  - An empty scope gives `false()`.
  - `instance_ids` narrows the result with `AND instance_id = ANY(:instance_ids)`. Instance ids outside the scope therefore just produce no rows, with no error.
- **Service.** `CallLogService.scope(user) -> LogScope` builds the scope with `InstanceRepository.list_visible(user.id)` and `AppRepository.list_visible(user.id)`.
  - `search(user, filters, cursor)`, `get(user, log_id)` and `export(user, filters, tz)` all compute the scope first.
  - `get` raises `LogNotFound` when the entry's `instance_id` is not in `admin_instance_ids` and its `app_id` is not in `member_app_ids`.
  - `get` sets `payload = None` unless the entry's instance is in `admin_instance_ids`.
  - `from > to` keeps the existing `InvalidLogRange` 422.
- **Routes**, under prefix `/logs`, tag `logs`, with a session required:
  - `GET /logs`: today's query parameters, plus `instance_id: list[DbId] | None = Query(None)`. Same response shape, and each item gains `instance_id` and `instance_name`.
  - `GET /logs/export`: declared before `/{log_id}`. The CSV header becomes `created_at,instance_name,app_id,app_name,key_prefix,model,method,status,duration_ms,ids_count,param_names,request_bytes,response_bytes,error_name,error_message`. The formula guard also covers `instance_name`. The filename becomes `logs-<from date>-<to date>.csv`.
  - `GET /logs/{log_id: LogId}`: the detail, with the same body rules as today.
- **Removed:** `GET /instances/{id}/logs`, `/logs/export` and `/logs/{log_id}`.
- **Produces, for Tasks 2 and 6:** `LogScope`, `CallLogService.scope`, and the `/logs` routes and response shapes above.

- [ ] **Step 1: Write the failing tests** (`tests/test_logs_api.py`)
  - Move every existing case to the new routes: paging, filters, quick search, count cap, export, bad cursor, ranges and the empty-`app_ids` fail-closed case (now an empty `LogScope`).
  - Visibility and narrowing:
    - `test_global_list_spans_visible_instances`: Alice is admin of I1 and I2; she gets entries from both, and each item has `instance_name`.
    - `test_instance_filter_narrows`: `instance_id=I1` returns only I1's entries. `instance_id=I1&instance_id=I2` returns both.
    - `test_invisible_instance_ignored` (Review Focus 1): Bob is a member of A1 on I1 only.
      - `instance_id=I2` returns 200, `items == []` and `count == 0`.
      - `instance_id=I1&instance_id=I2` returns only A1 entries.
    - `test_member_cannot_widen` (Review Focus 1): for Bob, `app_id=A2` (another app of I1) returns an empty page, and `GET /logs/{id of an A2 entry}` returns 404.
    - `test_member_detail_has_no_body`, `test_admin_detail_has_body`: unchanged semantics, on `/logs/{id}`.
    - `test_no_visible_instance_empty` (Review Focus 2): Carol has no role anywhere and gets 200, `items == []` and `count == 0` on `/logs`. The export gives only the header row, and `/logs/{id}` gives 404.
  - Export and route removal:
    - `test_export_has_instance_name`: the header row is the column list above, and the rows carry the instance name.
    - `test_old_routes_gone`: `GET /instances/{id}/logs` returns 404.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run all the tests.** Run `uv run pytest -v`; all must pass.
- [ ] **Step 5: Commit:** `git commit -m "feat: global logs routes with one visibility scope"`

---

### Task 2: Log statistics route (backend)

**Files:**
- Modify:
  - `src/domain/call_log.py`
  - `src/adapters/sqlalchemy/call_log.py`
  - `src/services/call_logs.py`
  - `src/routes/users/logs.py`
  - `src/schemas/instances/call_log.py`
- Test: `tests/test_logs_stats.py`.

**Interfaces:**
- **Types:**
  ```python
  STATS_MAX_RANGE = timedelta(days=31)
  @dataclass
  class LogBucket: start: datetime; success: int; error: int
  @dataclass
  class LogStats:
      count: int; error_count: int; p50_duration_ms: int | None
      bucket: Literal["hour", "day"]; buckets: list[LogBucket]
      top_errors: list[tuple[str, int]]   # (error_name, count), at most 5, errors only, count desc then name
  ```
- **Repository:** `stats(filters: LogFilters, bucket: Literal["hour","day"], tz: str) -> LogStats`. It applies the same scope predicate and filters as `search`, `q` included.
  - `p50` is `percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms)`, rounded, and `None` when there are no rows.
  - Buckets use `date_trunc(:bucket, created_at, :tz)`. `tz` is the `APP_TIMEZONE` name, so day buckets start at local midnight.
  - Every bucket from `date_from` to `date_to` is returned, empty ones with zeros, in ascending order.
  - Error means `status >= 300`.
- **Service:** `CallLogService.stats(user, filters) -> LogStats`.
  - It raises `InvalidLogRange`-style 422 (new `LogStatsRangeTooLong(Unprocessable)`, field `from`) when `to - from > STATS_MAX_RANGE`.
  - The bucket is `hour` when `to - from <= 48 h`, `day` otherwise.
- **Route:** `GET /logs/stats`, declared before `/{log_id}`. It takes the same filters as `GET /logs`, without the cursor, and returns:
  ```
  {count, error_count, p50_duration_ms, bucket, buckets: [{start, success, error}], top_errors: [{error_name, count}]}
  ```
  `start` is rendered in `APP_TIMEZONE`.

- [ ] **Step 1: Write the failing tests** (`tests/test_logs_stats.py`)
  - `test_stats_counts`: 3 calls with status 200, 2 with 403 and 1 with 502 give `count == 6` and `error_count == 3`. With durations 10, 20, 30, 40, 50 and 60, `p50_duration_ms == 35`.
  - `test_buckets_hourly_filled`: a 6-hour range gives `bucket == "hour"` and exactly 6 buckets; the hours without calls have `success == error == 0`.
  - `test_buckets_daily`: a 7-day range gives `bucket == "day"` and 7 buckets.
  - `test_top_errors`: `top_errors` is ordered by count and limited to 5, and success rows never appear in it.
  - `test_stats_follow_filters`: the result follows `q`, `app_id`, `outcome` and `instance_id`.
  - `test_stats_scope` (Review Focus 1, 2): a member's stats count only their apps' rows. A user with no role gets `count == 0`, the zero-filled buckets, and `p50_duration_ms is None`.
  - `test_stats_range_limit` (Review Focus 3): a 32-day range gives 422 on `/logs/stats`, while `/logs` and `/logs/export` with the same range give 200.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run all the tests.** Run `uv run pytest -v`.
- [ ] **Step 5: Commit:** `git commit -m "feat: log statistics for the logs dashboard"`

---

### Task 3: Full-width layout, sidebar, instance sub-navigation (client)

**Files:**
- Modify:
  - `web/src/layouts/AppLayout.vue`: drop `max-width: var(--app-content-max)` and `margin: 0 auto`; check the other uses of `--app-content-max`.
  - `web/src/layouts/AppSidebar.vue`
  - `web/src/router/index.ts`
  - `web/src/views/InstanceDetailView.vue`: becomes the layout, with a header, a sub-navigation and `<RouterView>`.
  - `web/src/views/AppDetailView.vue`: the Logs button.
- Create:
  - `web/src/views/instance/InstanceAppsView.vue`, with today's Apps tab content and a "View logs" link;
  - `InstanceModelsView.vue`, which hosts `ModelsPanel` until Task 4;
  - `InstanceAccessView.vue`, which hosts today's Admins `MembersPanel` until Task 5;
  - `InstanceSettingsView.vue`, with today's Details content plus a "Danger zone" with Delete, admins only.
- Delete: nothing yet. `LogsPanel` and `LogDetailDrawer` are removed in Task 6.

**Interfaces:**
- **Routes:**
  - `instances/:instanceId(\d+)` with children `apps` (name `instance-apps`), `models` (`instance-models`), `access` (`instance-access`) and `settings` (`instance-settings`).
  - The empty child redirects to `apps`.
  - The parent route named `instance` must keep working for existing links (`{ name: 'instance', params }`): it lands on `apps`.
  - **Legacy query:** a `beforeEnter` on the parent maps `?tab=`:
    - `apps` → `instance-apps`;
    - `models` → `instance-models`;
    - `admins` → `instance-access`;
    - `details` → `instance-settings`;
    - `logs` → `{ name: 'logs', query: { instance: id } }`.
  - `access` is only reachable by admins: a member landing on it is redirected to `apps`.
- **Logs route placeholder:** `logs` at `/logs`, with the title "Logs". Its view is created in Task 6; for this task, make it a minimal placeholder with the title "Logs".
- **Sub-navigation:**
  - a vertical list on the left of the instance content, items Apps, Models, Access (admins only) and Settings, using PrimeIcons `pi pi-th-large`, `pi pi-database`, `pi pi-users` and `pi pi-cog`;
  - `RouterLink` with an active state;
  - below 900 px it becomes a horizontal, scrollable row.
- **Sidebar order:**
  1. brand;
  2. Instances;
  3. **Logs** (`pi pi-list`, route `logs`);
  4. the Apps section;
  5. a spacer;
  6. **Docs** (`pi pi-book`, route `api-docs`; the label changes from "API" to "Docs", the path `/docs/api` is unchanged), pinned just above the account card;
  7. the account card.
- **Links to logs:**
  - the app page's Logs button and each app row's "View logs" go to `{ name: 'logs', query: { instance: id, app: appId } }`;
  - the instance "View logs" goes to `{ name: 'logs', query: { instance: id } }`.

- [ ] **Step 1: Implement.**
- [ ] **Step 2: Verify.** Run the three client commands; all must exit 0.
- [ ] **Step 3: Report.** List every old `?tab=` value and the route it now lands on (Review Focus 4). The client is not committed.

---

### Task 4: Allowed models section (client)

**Files:**
- Modify: `web/src/views/instance/InstanceModelsView.vue`.
- Create:
  - `web/src/components/models/AllowedModelsCard.vue`;
  - `web/src/components/models/AddModelsDialog.vue`;
  - `web/src/components/models/CatalogueCard.vue`, built from today's `ModelsPanel.vue`, which is then deleted.

**Interfaces:**
- Uses the existing catalogue API in `web/src/api/instances.ts`: list models, `PATCH …/models/allowed` with `{model_ids, allowed}`, and sync.
- **`AllowedModelsCard`:**
  - title "Models allowed for apps";
  - the help line, verbatim: "Apps on this instance can only call these models. Key rights are set per model, on each key.";
  - a table of technical name, label, keys with rights (`key_count`), and an admin-only **Remove** button on each row;
  - Remove asks `confirmAction` when `key_count > 0`, with this text: "N keys have rights on this model. They stay stored but are inactive until the model is allowed again.";
  - an admin-only **Add models** button;
  - the empty state, verbatim: "No model is allowed yet: apps cannot call anything. Add the models your apps need."
- **`AddModelsDialog`:**
  - a search over the available, not-yet-allowed catalogue models (technical name or label);
  - multi-select;
  - a primary button "Allow N models", disabled at 0;
  - keep today's confirmation above the bulk threshold (`BULK_ALLOW_CONFIRM` in `ModelsPanel`);
  - after allowing: `notify` and a refresh.
- **`CatalogueCard`:**
  - title "Odoo model catalogue", collapsed by default (a PrimeVue `Panel` with `toggleable` and `collapsed`);
  - today's search, availability, last sync and **Synchronise** button;
  - an Allowed tag per row, and an admin-only Allow/Remove action on each row.
- Members see both cards read-only, with no buttons.

- [ ] **Step 1: Implement.**
- [ ] **Step 2: Verify.** Run the three client commands.
- [ ] **Step 3: Report.** The client is not committed.

---

### Task 5: Access section (client)

**Files:**
- Modify: `web/src/views/instance/InstanceAccessView.vue`.
- Create: `web/src/components/access/AppMembersTable.vue`.

**Interfaces:**
- **Admins block:**
  - title "Admins";
  - the help line, verbatim: "Admins manage this instance: apps, models, keys, debug mode, and who has access.";
  - the existing `MembersPanel`, with the admin load, add and remove calls.
- **App members block:**
  - title "App members";
  - the help line, verbatim: "App members see only the apps they belong to, and those apps' logs (without request bodies).";
  - `AppMembersTable` loads the instance's apps, then each app's members, in parallel, through the existing per-app members API;
  - the table has a User column (username, email) and an Apps column (links to each app page, where membership is managed);
  - it lists only users with at least one app;
  - if some calls fail, it shows what loaded, the line "Some apps could not be loaded", and a `notifyError`;
  - the empty state reads "No app member yet. Add members from each app's page."
- The view is admins only; the route guard comes from Task 3.

- [ ] **Step 1: Implement.**
- [ ] **Step 2: Verify.** Run the three client commands.
- [ ] **Step 3: Report.** The client is not committed.

---

### Task 6: Logs page, with table and docked detail (client)

**Files:**
- Modify:
  - `web/src/api/types.ts`: `CallLog.instance_id` and `CallLog.instance_name`; `LogFilters.instance_ids`;
  - `web/src/api/instances.ts`: `logsApi.list`, `get` and `export` move to `/logs`, with `instance_id` repeated in the query;
  - `web/src/router/index.ts`: the real `logs` view.
- Create:
  - `web/src/views/LogsView.vue`;
  - `web/src/components/logs/LogsFilterBar.vue`;
  - `web/src/components/logs/LogsTable.vue`;
  - `web/src/components/logs/LogDetailPanel.vue`;
  - `web/src/components/JsonTree.vue`.
- Delete: `web/src/components/LogsPanel.vue` and `web/src/components/LogDetailDrawer.vue`. Keep `web/src/utils/callLog.ts` and reuse it.

**Interfaces:**
- **URL state.** Every filter lives in the route query:
  - `instance` (repeatable), `app`, `model`, `method`, `status` (`success` or `error`), `q`;
  - `period` (`1h`, `24h`, `7d` or `30d`; default `24h`), or `from` and `to` for a custom range;
  - `log`, the open entry.
  
  Changing a filter replaces the query (no new history entry per keystroke) and reloads the data.
- **Filter bar:**
  - Instance: a multi-select of the visible instances, from the workspace store.
  - App: options narrowed by the chosen instances, from the workspace store.
  - Model: text.
  - Method: text.
  - Status: All, Success, Error.
  - Period: Last hour, Last 24 hours, Last 7 days, Last 30 days, Custom (DatePicker range).
  - Search, debounced 300 ms.
  - Export CSV: it keeps today's streaming, Blob fallback and confirmation above 10 000 rows, on the new route.
- **Table:**
  - columns: Time (`formatDateTime`), Instance, App, Key (mono), Model, Method, Status (a tag through `statusSeverity`) and Duration (`durationLabel`);
  - a header line "N results", or "10 000+ results" when capped;
  - "Load more" on `next_cursor`;
  - the selected row is highlighted, and the rows are focusable buttons that open on Enter.
  - Keep the existing race guard (the sequence number) and the fix for stale filters.
- **Detail panel:**
  - Placement and size:
    - PrimeVue `Splitter` with the table panel on the left and the detail panel on the right, default sizes 55 and 45;
    - the sizes are remembered in `localStorage` under the key `apik-middleware-ui.logs-split`, with a try/catch;
    - when the content width is under 1100 px, the panel replaces the table, with a back arrow.
  - Opening and closing:
    - opening sets `log=<id>`, and closing removes it;
    - `Esc` closes;
    - `↑`/`k` and `↓`/`j` move to the previous and next loaded row, and are ignored while focus is in an input.
    - An entry opened from the URL that is not in the loaded rows keeps previous and next disabled.
    - A 404 shows "This log entry does not exist or is not visible to you." in the panel, and the page keeps working (Review Focus 4).
  - Content: the header `model / method`, status tag, duration, previous, next and close. Then, in this order:
    1. **Summary:**
       - time;
       - instance and app, as links to the instance and app pages;
       - key prefix;
       - ids count;
       - parameter names;
       - request and response bytes.
    2. **Error:** name and message, when present.
    3. **Request body** and **Response body** through `JsonTree`, only when present, each with a copy button (`navigator.clipboard?.writeText`, `notify`, and `notify.error('Could not copy to the clipboard')`) and "(truncated at 1 MB)" when truncated.
    4. **Notes**, verbatim:
       - for a non-admin with `has_payload`: "Bodies are visible to instance admins only.";
       - for an admin without a body: "Bodies are kept only while the app's debug mode is on."
- **`JsonTree`:**
  - props `value: unknown` and `collapsedDepth = 2`;
  - parses a string with `JSON.parse` in a try/catch, and falls back to a `<pre>`;
  - recursive, with toggles on objects and arrays, item counts when collapsed, and token colours from `--p-*` tokens;
  - text through interpolation only.
- The app filter keeps the deleted apps' rows visible to admins under their stored `app_name` (design §4.7.3).

- [ ] **Step 1: Implement.**
- [ ] **Step 2: Verify.**
  - Run the three client commands.
  - Also prove `JsonTree`'s parse and fallback logic in a small script with `node --input-type=module` (the project has no vitest), and include its output.
- [ ] **Step 3: Report.**
  - List what the browser must check: split resize, narrow-width mode, keyboard, deep links.
  - The client is not committed.

---

### Task 7: KPIs and chart on the Logs page (client)

**Files:**
- Modify:
  - `web/src/api/types.ts` (`LogStats`);
  - `web/src/api/instances.ts` (`logsApi.stats`);
  - `web/src/views/LogsView.vue`.
- Create:
  - `web/src/components/logs/LogsKpis.vue`;
  - `web/src/components/charts/StackedBarChart.vue`.

**Interfaces:**
- **Loading.** `LogsView` loads the stats with the same filters as the list, without the cursor. It uses its own race guard, and reloads whenever the list reloads (not on "Load more").
- **`LogsKpis`.** Four figures, then a list:
  - Calls (count, with a thousands separator);
  - Error rate (`error_count / count`, one decimal, "—" when count is 0);
  - Median duration (`p50_duration_ms` ms, "—" when null);
  - the chart;
  - the top errors as clickable chips that set `q=<error_name>` and `status=error`.
- **Long ranges.** On a 422 for a range over 31 days, the KPI zone shows exactly "Statistics are available for periods up to 31 days", and the table is unaffected.
- **`StackedBarChart`.**
  - Props: `buckets: {start: string, success: number, error: number}[]` and `bucket: 'hour' | 'day'`.
  - Drawing: in-house SVG with a responsive width (viewBox), success and error stacked, colours from the success and danger tokens.
  - Axis labels: about 6, using the hour for `hour` and the day/month for `day`.
  - Each bar has a native `<title>` tooltip "start · N ok · M errors".
  - The whole chart has `role="img"` and an `aria-label` summary.

- [ ] **Step 1: Implement.**
- [ ] **Step 2: Verify.** Run the three client commands.
- [ ] **Step 3: Report.** The client is not committed.

---

### Task 8: Browser and end-to-end check (controller, no commit)

- [ ] Run a throwaway backend on the test DB and a Vite dev server on non-default ports, and check with Playwright:
  - full width;
  - sidebar order, with Docs at the bottom;
  - the instance sub-navigation and the legacy `?tab=` redirects;
  - the Models add and remove flow;
  - the Access page as admin, and hidden for a member;
  - the Logs page:
    - filters stored in the URL;
    - the table and "Load more";
    - opening, resizing and closing the split;
    - keyboard navigation;
    - a deep link `?log=`, including an invisible id;
    - the narrow-width mode;
    - KPIs and the chart;
    - the 31-day message;
    - export;
  - dark mode on the new pages;
  - zero non-local requests.
- [ ] Update the scratchpad `e2e.py` log checks to the `/logs` routes and run it against odoo-test 18 and 19.
- [ ] Remove only the files the check itself created.
- [ ] Record the outcome in the ledger.
