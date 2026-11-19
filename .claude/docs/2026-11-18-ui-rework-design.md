# UI rework: full-width layout, global Logs page, clearer instance pages — design

Date: 2026-11-18. Approved by the owner in conversation, the same day.
Builds on `docs/2026-11-13-odoo-adapters-key-rights-design.md` (Lots 1-5 and §5.6).

## 1. Intent

The owner finds the UI still not right after Lots 3-5. Five points:

1. **Centred content.** The content column has a maximum width and is centred, which wastes wide screens.
2. **No Logs entry in the sidebar.** Logs are only a tab inside each instance.
3. **Log detail.** The detail opens in a drawer that slides over the list. The owner wants a fixed panel on the right instead, "more like what Langfuse does for log analysis".
4. **Instance tabs.** The tabs on the instance page are not pretty.
5. **Allowed models.** It is unclear how to add a model to the instance's allowed models, or how to remove one.

A sixth point was clarified with the owner: "admins" versus "app members". The rights model stays exactly as it is, and only the wording and layout must make it understandable.

**Also approved: the Docs link.** The API page (§5.6 of the main design) moves to the bottom of the sidebar. It is renamed "Docs" and keeps its icon.

## 2. Goals, non-goals, anti-goals

**Goals**
- Content uses the full width of the window.
- A global Logs page in the sidebar, Langfuse-style:
  - a list on the left;
  - a docked, resizable detail panel on the right;
  - a filter bar;
  - KPIs and a small chart of calls over time.
- An instance page without tabs, where every section is easy to find.
- Adding and withdrawing allowed models is obvious.
- The access screen says in plain words what an admin is and what an app member is.

**Non-goals**
- Any change to rights, roles or who sees what. Lot 1 rules and §5.5 "Who sees what" are unchanged.
- New log data. The logs are those of Lot 5.
- Alerting, saved views, live tail.

**Anti-goals**
- A log page that is slower or less safe than today's per-instance one: no body for non-admins, no unbounded query.
- A UI change that breaks the existing deep links. The API docs links from the app page (`/docs/api?app=…`) must keep working.

## 3. Approaches

**Logs scope.** Global page versus one page per instance. The owner asked for a Logs entry in the sidebar, and the global page was proposed and approved. One page per instance would have reused today's routes, but it needs an instance choice before seeing anything.

**Detail.** A docked split panel versus a drawer. The owner chose docked.

**Splitter.** PrimeVue's `Splitter` component, already a dependency, rather than a hand-written resizer **[author's call]**.

**Instance page without tabs.**
- **Chosen: a vertical sub-navigation inside the instance page**, like a settings page. Each section is a real route:
  - `/instances/:id/apps`
  - `/instances/:id/models`
  - `/instances/:id/access`
  - `/instances/:id/settings`
  - `/instances/:id` redirects to `apps`.
- **Set aside:** stacked sections, which the owner had already rejected in an earlier round, and restyled tabs, which the owner finds ugly.
- This choice is the **[author's call]**; the owner approved "replace the tabs" without choosing the form.

## 4. Design

### 4.1 Layout and sidebar

- **Full width.** `AppLayout.vue` drops `max-width: var(--app-content-max)` and `margin: 0 auto` from the content column. Horizontal padding stays. Other uses of `--app-content-max` follow the same change.
- **Sidebar, top to bottom:**
  1. brand;
  2. **Instances**;
  3. **Logs** (new, icon `pi pi-list`);
  4. the Apps section, as today;
  5. pushed to the bottom: **Docs** (icon `pi pi-book`, route `api-docs`, path `/docs/api` unchanged);
  6. the account card.

### 4.2 Global Logs page (`/logs`)

**Who sees what** (§5.5, unchanged):
- On an instance where the user is admin, the user sees every entry.
- On an instance where the user is a member of some apps, the user sees the entries of those apps only.
- Request and response bodies are shown only to admins of the entry's instance, and only when they were kept.
- Instances where the user has no role do not exist for them.

**Filter bar**
- Filters:
  - Instance (multi-select, default: all visible);
  - App (narrowed by the chosen instances);
  - Model (text);
  - Method;
  - Status: All, Success or Error;
  - Period: Last hour, Last 24 hours (default), Last 7 days, Last 30 days or Custom;
  - search, debounced 300 ms;
  - Export CSV.
- Filters live in the URL query, so a view can be shared and the back button works.
- The old per-instance links (`?tab=logs&app=<id>`) become `/logs?instance=<id>&app=<id>`.
- The default period moves from 7 days to 24 hours **[author's call]**: it is the usual first look, and it is cheaper.

**KPIs and chart**, above the table:
- number of calls;
- error rate (status ≥ 300, the same rule as `outcome=error`);
- median duration;
- a bar chart of calls per bucket, success and error stacked;
- the top 5 `error_name` values with their counts, clickable to filter.

The bucket is an hour up to 48 hours, then a day **[author's call]**. KPIs follow the filters, except the cursor. Stats are computed only for ranges of 31 days or less. Beyond that, the KPI zone says "Statistics are available for periods up to 31 days" **[author's call: bounds the aggregate cost on a 180-day partitioned table]**.

**Table**
- Columns: Time, Instance, App, Key, Model, Method, Status (a tag), Duration.
- Newest first, keyset paging with "Load more" (page 50), count capped at "10 000+". All of this as today.
- The selected row is highlighted.

**Detail panel**
- **Docking.** The panel is docked to the right inside a PrimeVue `Splitter`:
  - default sizes 55/45;
  - the width can be dragged, and it is remembered in `localStorage` for the browser;
  - below 1100 px of content width, the panel takes the full content width over the table, with a back arrow instead of a split **[author's call]**.
- **Opening.** Clicking a row opens it and adds `log=<id>` to the URL. Reloading or sharing the URL opens the same entry.
- **Header:**
  - `model / method`;
  - the status tag;
  - the duration;
  - previous and next buttons (keyboard `↑`/`↓` or `k`/`j`), which move within the loaded rows;
  - a close button (`Esc`).
- **Body, in this order:**
  1. **Summary:**
     - time (`formatDateTime`);
     - instance and app (links);
     - key prefix;
     - ids count;
     - parameter names;
     - request and response sizes.
  2. **Error**, when present: name and message.
  3. **Request body** and **Response body**, only when present: a collapsible JSON tree with syntax colours, a copy button, and "(truncated at 1 MB)" when truncated. Invalid JSON, for example truncated text, falls back to a plain `<pre>`.
  4. For non-admins: a note that bodies are visible to instance admins only. For admins with no body: "Bodies are kept only while the app's debug mode is on."
- **JSON viewer.** A small in-house component, with no new dependency **[author's call]**. It renders text through interpolation, never `v-html`. Objects and arrays deeper than 2 levels start collapsed.

**Backend for the global page.** New routes under `/logs`, with a session required:

| Route | What it does |
|---|---|
| `GET /logs` | Today's query parameters, plus `instance_id`, repeatable. Returns `{items, next_cursor, count, count_capped}`, and each item gains `instance_id` and `instance_name`. |
| `GET /logs/{log_id}` | One entry. 404 when the user cannot see it. |
| `GET /logs/export` | Streamed CSV with the same filters. The CSV gains an `instance_name` column after `created_at`. |
| `GET /logs/stats` | `{count, error_count, p50_duration_ms, buckets: [{start, success, error}], top_errors: [{error_name, count}]}`. 422 when the range exceeds 31 days. |

- **Visibility, one rule.** It is built once per request from the user's roles: `(instance_id IN admin_instances) OR (app_id IN member_apps)`. A filter can narrow it, never widen it.
  - If the visible set is empty, the result is empty. The empty set means nothing, never "no restriction", as in the Lot 5 ruling.
  - Bodies: admin of the entry's instance only.
- **Per-instance routes removed.** The routes `/instances/{id}/logs…` are removed once the UI no longer uses them **[author's call: one place for the rules]**. Their tests move to the global routes.
- **Indexes.** The existing indexes `(instance_id, created_at DESC)` and `(app_id, created_at DESC)` serve both branches of the visibility rule. No new index is planned. If the planner needs one, the plan says so.

### 4.3 Instance page

- **Header** (unchanged content): name, URL, role tag, and the Edit and Delete actions for admins.
- **Sub-navigation:** a vertical list on the left of the instance content, highlighting the current item. Below 900 px it becomes a horizontal scrollable row.
  - **Apps:** today's Apps tab content.
  - **Models**, see 4.4.
  - **Access** (admins only for managing; members see a read-only view), see 4.5.
  - **Settings:** today's "Details" content (database, API type, Odoo login, masked API key), plus the danger zone with Delete.
- A link "View logs" on the Apps section and on each app row opens `/logs?instance=<id>` or `/logs?instance=<id>&app=<id>`.
- **Old links.** `?tab=` URLs redirect to the matching sub-route:
  - `?tab=logs` goes to `/logs?instance=<id>`;
  - `?tab=admins` goes to `access`;
  - `?tab=details` goes to `settings`.

### 4.4 Allowed models

Two clearly separate blocks.

1. **"Models allowed for apps"**, first.
   - Explanation, one sentence: "Apps on this instance can only call these models. Key rights are set per model, on each key."
   - A table of allowed models: technical name, label, number of keys with rights, and a **Remove** button on each row.
     - Remove asks for confirmation when keys hold rights on the model: "N keys have rights on this model. They stay stored but are inactive until the model is allowed again."
   - An **Add models** button, admins only, opens a dialog:
     - a searchable list of the catalogue's models that are available and not yet allowed;
     - multi-select, then "Allow N models".
   - Empty state: "No model is allowed yet: apps cannot call anything. Add the models your apps need."
2. **"Odoo model catalogue"**, below and collapsed by default.
   - The full synced catalogue: search, availability, last sync and the **Synchronise** button.
   - Each row shows whether the model is allowed, with an Allow/Remove action for admins. This keeps today's bulk path available.

Backend: the existing catalogue routes are enough (list, `PATCH …/models/allowed`, sync).

### 4.5 Access

- **Admins** block.
  - Explanation: "Admins manage this instance: apps, models, keys, debug mode, and who has access."
  - The existing add and remove actions, by username or email. "Last admin" protection as today.
- **App members** block.
  - Explanation: "App members see only the apps they belong to, and those apps' logs (without request bodies)."
  - A read-only table: user, then the apps they are members of, as links to each app page, where membership is managed.
  - Built in the client from the existing per-app members routes. The number of apps per instance is small **[author's call: no new route]**.
- Members, as opposed to admins, see their own membership only, as today.

### 4.6 Unchanged

- App page, keys, rights dialog and debug switch.
- Docs page content.
- All backend rules.
- The app page "Logs" button now opens `/logs?instance=<id>&app=<id>`.

### 4.7 Points settled after the builder check [author's calls]

**Access**
1. **Access for members.** The **Access** entry of the sub-navigation is shown to admins only, as the Admins tab is today. A member never sees the admin list or other people's memberships. This keeps the rights unchanged.
2. **App members table.**
   - It is built with one call per app. It lists only users who are members of at least one app.
   - If some calls fail, the table shows what loaded, a `notifyError` message, and the line "Some apps could not be loaded".
   - No bulk route is added. If an instance has more than 50 apps, the plan may add one.

**Logs filters**
3. **Instance and App filters.** They are populated from the data the sidebar already loads: the visible instances, and the apps per instance. No new route is needed.
   - Log rows keep `app_name` and stay visible to admins after the app is deleted.
   - A member does not see them, because the app is no longer theirs.
4. **Instance ids the user cannot see.** On `GET /logs`, `GET /logs/export` and `GET /logs/stats`, an `instance_id` the user cannot see is ignored without an error. If none is visible, the result is empty, never 404. `GET /logs/{log_id}` keeps the 404 rule.
5. **The other filters.**
   - **Method** is free text, as the API has today.
   - **Status** All/Success/Error maps to `outcome`.
   - The API keeps the `api_key_id` filter, but the UI has no Key filter in this lot.

**Statistics**
6. **What the statistics cover.**
   - The stats follow every filter, including `q`.
   - `top_errors` counts error rows only.
   - The 31-day limit applies to `to - from`. "Last 30 days" counts back from now.
   - Above 31 days, only the KPI zone changes. The table and the export keep working.
7. **Chart.** It is an in-house SVG bar chart. `chart.js` is not added.

**Detail panel**
8. **Previous and next.** For an entry opened from the URL that is not in the loaded rows, the previous and next buttons are disabled until the row is found among the loaded rows.

## 5. Constraints

The global constraints of the earlier plans still apply. The main ones:
- Only `--app-*` and `--p-*` tokens.
- `notify`, `notifyError`, `confirmAction` and `formatDateTime`.
- `web/` is not a git repository: verify with `npm run type-check && npm run lint && npm run build-only`.
- Backend tests with `uv run pytest`, with no network.
- The 404-not-403 rule for unrelated users.

## 6. Left to the builder

- Exact spacing, the colours of the chart series within the tokens, and the chart library choice: PrimeVue `Chart` needs `chart.js`. If adding it is unwanted, a small SVG bar chart is enough. Plan's call.
- The SQL shape of the stats query (`percentile_cont`, `date_trunc`, or `date_bin` for buckets).
