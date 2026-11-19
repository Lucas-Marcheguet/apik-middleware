<script setup lang="ts">
/**
 * Global Logs page: filter bar, table, and the open entry docked on the right
 * in a resizable split (or in place of the table on a narrow page).
 *
 * The route query is the single source of truth for the filters and the open
 * entry (`log`); see utils/callLog.ts for its schema. Visibility is enforced by
 * the API: admins see all of their instances' calls, members their apps' only.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Splitter, { type SplitterResizeEndEvent } from 'primevue/splitter'
import SplitterPanel from 'primevue/splitterpanel'

import PageHeader from '@/components/PageHeader.vue'
import LogDetailPanel from '@/components/logs/LogDetailPanel.vue'
import LogsKpis, { type LogStatsFailure } from '@/components/logs/LogsKpis.vue'
import LogsFilterBar from '@/components/logs/LogsFilterBar.vue'
import LogsTable from '@/components/logs/LogsTable.vue'
import { logsApi } from '@/api/instances'
import { ApiError } from '@/api/client'
import type { CallLog, LogFilters, LogStats } from '@/api/types'
import { useWorkspaceStore } from '@/stores/workspace'
import {
  apiFiltersOf,
  logIdFromQuery,
  parseLogsQuery,
  patchQuery,
  type LogsExtraApp,
} from '@/utils/callLog'
import { notifyError } from '@/utils/errors'

const route = useRoute()
const router = useRouter()
const workspace = useWorkspaceStore()

/** Below this content width, the detail panel replaces the table. */
const NARROW_WIDTH_PX = 1100
const SPLIT_STORAGE_KEY = 'apik-middleware-ui.logs-split'
const DEFAULT_SPLIT: [number, number] = [55, 45]
const TABLE_MIN_SIZE = 30
const DETAIL_MIN_SIZE = 25

// ------------------------------------------------------------------- URL state

const state = computed(() => parseLogsQuery(route.query))
/** Changes with the filters only: opening an entry does not reload the list. */
const filtersKey = computed(() => JSON.stringify(state.value))
const logId = computed(() => logIdFromQuery(route.query))

function replaceQuery(patch: Record<string, string | null>) {
  void router.replace({ query: patchQuery(route.query, patch) })
}

// ------------------------------------------------------------------------ list

const rows = ref<CallLog[]>([])
const nextCursor = ref<string | null>(null)
const count = ref(0)
const countCapped = ref(false)
const loading = ref(false)
const loadingMore = ref(false)

// Request-order guard: only the latest reload may update the list.
let seq = 0

/** Exact filters (including the from/to window) of the loaded list: "Load more" pages with them. */
let loadedFilters: LogFilters | null = null

// ------------------------------------------------------------------- stats

const stats = ref<LogStats | null>(null)
const statsLoading = ref(false)
const statsFailure = ref<LogStatsFailure | null>(null)

// Own request-order guard: a failure here never touches the table.
let statsSeq = 0
// The previous stats request is aborted when a new reload starts, and on unmount.
let statsAbort: AbortController | null = null

async function loadStats(filters: LogFilters) {
  const current = ++statsSeq
  statsAbort?.abort()
  const controller = new AbortController()
  statsAbort = controller
  statsLoading.value = true
  try {
    const result = await logsApi.stats(filters, controller.signal)
    if (current !== statsSeq) return
    stats.value = result
    statsFailure.value = null
  } catch (error) {
    // Aborted (superseded or unmounted): neither a failure nor a toast.
    if (controller.signal.aborted || current !== statsSeq) return
    stats.value = null
    const range = error instanceof ApiError && error.status === 422
    // One toast per outage, not one per filter change.
    if (!range && statsFailure.value !== 'failed') notifyError(error)
    statsFailure.value = range ? 'range' : 'failed'
  } finally {
    if (current === statsSeq) statsLoading.value = false
  }
}

/** A top-error chip: filter the list (and the statistics) on that error. */
function filterByError(errorName: string) {
  replaceQuery({ q: errorName, status: 'error' })
}

async function reload() {
  const current = ++seq
  // A period counts back from now: computed here, at fetch time.
  const filters = apiFiltersOf(state.value)
  nextCursor.value = null
  loadedFilters = null
  loading.value = true
  // Same filters object as the list, so the two can never diverge.
  void loadStats(filters)
  try {
    const page = await logsApi.list(filters)
    if (current !== seq) return
    loadedFilters = filters
    rows.value = page.items
    nextCursor.value = page.next_cursor
    count.value = page.count
    countCapped.value = page.count_capped
  } catch (error) {
    if (current !== seq) return
    notifyError(error)
    // The rows on screen would not match the filters any more.
    rows.value = []
    count.value = 0
    countCapped.value = false
  } finally {
    if (current === seq) loading.value = false
  }
}

async function loadMore() {
  const cursor = nextCursor.value
  const filters = loadedFilters
  if (!cursor || !filters) return
  const current = seq
  loadingMore.value = true
  try {
    const page = await logsApi.list(filters, cursor)
    if (current !== seq) return
    rows.value = [...rows.value, ...page.items]
    nextCursor.value = page.next_cursor
  } catch (error) {
    notifyError(error)
  } finally {
    loadingMore.value = false
  }
}

watch(filtersKey, () => {
  // The route also changes on the way out of this page: do not reload then.
  if (route.name === 'logs') void reload()
})
void reload()

/** Apps seen in the rows but not in the workspace (deleted; rows kept for admins). */
const extraApps = computed<LogsExtraApp[]>(() => {
  const known = new Set(workspace.groups.flatMap((g) => g.apps.map((a) => a.id)))
  const extra = new Map<number, LogsExtraApp>()
  for (const row of rows.value) {
    if (!known.has(row.app_id) && !extra.has(row.app_id)) {
      extra.set(row.app_id, { id: row.app_id, name: row.app_name, instanceId: row.instance_id })
    }
  }
  return [...extra.values()]
})

// ---------------------------------------------------------------- open entry

/** Index of the open entry among the loaded rows; -1 when opened from the URL and not loaded. */
const openIndex = computed(() =>
  logId.value === null ? -1 : rows.value.findIndex((r) => r.id === logId.value),
)
const openRow = computed(() => rows.value[openIndex.value] ?? null)
const hasPrevious = computed(() => openIndex.value > 0)
const hasNext = computed(() => openIndex.value >= 0 && openIndex.value < rows.value.length - 1)

function openLog(id: number) {
  if (id !== logId.value) replaceQuery({ log: String(id) })
}

function closeLog() {
  replaceQuery({ log: null })
}

function moveBy(step: -1 | 1) {
  if (openIndex.value < 0) return
  const target = rows.value[openIndex.value + step]
  if (target) openLog(target.id)
}

// -------------------------------------------------------------------- keyboard

/** PrimeVue overlays (teleported to <body>) that own the keyboard while open. */
const OVERLAY_SELECTOR = [
  '.p-select-overlay',
  '.p-multiselect-overlay',
  '.p-datepicker-panel:not(.p-datepicker-panel-inline)',
  '.p-dialog-mask',
  '.p-drawer-mask',
  '.p-popover',
].join(', ')

function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (target.isContentEditable) return true
  return target.closest('input, textarea, select, [contenteditable]:not([contenteditable="false"])') !== null
}

function onKeydown(event: KeyboardEvent) {
  if (logId.value === null) return
  if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return
  if (isTypingTarget(event.target) || document.querySelector(OVERLAY_SELECTOR) !== null) return
  switch (event.key) {
    case 'Escape':
      closeLog()
      break
    case 'ArrowUp':
    case 'k':
      moveBy(-1)
      break
    case 'ArrowDown':
    case 'j':
      moveBy(1)
      break
    default:
      return
  }
  event.preventDefault()
}

// --------------------------------------------------------------- layout

const root = ref<HTMLElement | null>(null)
const narrow = ref(false)
let observer: ResizeObserver | null = null

/** Remembered split, validated: two sizes in percent, each above its minimum. */
function storedSplit(): [number, number] {
  try {
    const raw = localStorage.getItem(SPLIT_STORAGE_KEY)
    if (!raw) return DEFAULT_SPLIT
    const value: unknown = JSON.parse(raw)
    if (
      Array.isArray(value) &&
      value.length === 2 &&
      value.every((v) => typeof v === 'number' && Number.isFinite(v)) &&
      value[0] >= TABLE_MIN_SIZE &&
      value[1] >= DETAIL_MIN_SIZE &&
      Math.abs(value[0] + value[1] - 100) < 1
    ) {
      return [value[0], value[1]]
    }
  } catch {
    // Storage unavailable or unreadable: the default split applies.
  }
  return DEFAULT_SPLIT
}

const split = storedSplit()

function onResizeEnd(event: SplitterResizeEndEvent) {
  const [table, detail] = event.sizes
  if (table === undefined || detail === undefined) return
  try {
    localStorage.setItem(SPLIT_STORAGE_KEY, JSON.stringify([table, detail]))
  } catch {
    // The split then only lasts until the page is reloaded.
  }
}

const mode = computed(() => {
  if (logId.value === null) return 'mode-list'
  return narrow.value ? 'mode-detail' : 'mode-split'
})

// ------------------------------------------- narrow page: reader's place, focus

const detailPanel = ref<InstanceType<typeof LogDetailPanel> | null>(null)

/** Nearest scrolling ancestor of the view (the layout's content area). */
function scrollParent(el: HTMLElement | null): HTMLElement | null {
  for (let node = el?.parentElement ?? null; node; node = node.parentElement) {
    const overflow = getComputedStyle(node).overflowY
    if (overflow === 'auto' || overflow === 'scroll') return node
  }
  return document.scrollingElement instanceof HTMLElement ? document.scrollingElement : null
}

/** Scroll position of the list when the panel replaced it (narrow page). */
let savedScrollTop: number | null = null
let lastOpenId: number | null = null

// Runs before the DOM update (flush "pre"): the table is still displayed, so
// the list's scroll position can be read before it is hidden.
watch([mode, logId], async ([now, id], [before]) => {
  if (id !== null) lastOpenId = id
  if (now === 'mode-detail') {
    const entering = before !== 'mode-detail'
    if (entering) savedScrollTop = scrollParent(root.value)?.scrollTop ?? null
    await nextTick()
    // Opening, or moving with previous/next: show the panel's header.
    detailPanel.value?.reveal()
    if (entering) detailPanel.value?.focusHeading()
    return
  }
  if (before !== 'mode-detail') return
  const top = savedScrollTop
  savedScrollTop = null
  // Widened while open: the split shows the table again, nothing to restore.
  if (now !== 'mode-list') return
  const rowId = lastOpenId
  await nextTick()
  const scroller = scrollParent(root.value)
  if (scroller && top !== null) scroller.scrollTop = top
  // Back on the list: the last entry's row is in view and focused.
  const button = root.value?.querySelector<HTMLElement>(`[data-log-id="${rowId}"]`)
  button?.scrollIntoView({ block: 'nearest' })
  button?.focus({ preventScroll: true })
})

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  if (root.value && typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width
      if (width !== undefined) narrow.value = width < NARROW_WIDTH_PX
    })
    observer.observe(root.value)
  }
})

onBeforeUnmount(() => {
  statsAbort?.abort()
  window.removeEventListener('keydown', onKeydown)
  observer?.disconnect()
  observer = null
})
</script>

<template>
  <div ref="root" :class="['logs-view', { narrow }]">
    <PageHeader title="Logs" />
    <LogsFilterBar :count-capped="countCapped" :extra-apps="extraApps" />

    <LogsKpis
      :stats="stats"
      :loading="statsLoading"
      :failure="statsFailure"
      @filter-error="filterByError"
    />

    <Splitter :class="['logs-split', 'panel', mode]" @resizeend="onResizeEnd">
      <SplitterPanel :size="split[0]" :min-size="TABLE_MIN_SIZE" class="table-pane">
        <LogsTable
          :rows="rows"
          :loading="loading"
          :loading-more="loadingMore"
          :count="count"
          :count-capped="countCapped"
          :has-more="nextCursor !== null"
          :selected-id="logId"
          :compact="mode === 'mode-split'"
          @open="openLog"
          @load-more="loadMore"
        />
      </SplitterPanel>
      <SplitterPanel :size="split[1]" :min-size="DETAIL_MIN_SIZE" class="detail-pane">
        <LogDetailPanel
          v-if="logId !== null"
          ref="detailPanel"
          :log-id="logId"
          :row="openRow"
          :has-previous="hasPrevious"
          :has-next="hasNext"
          :narrow="narrow"
          @previous="moveBy(-1)"
          @next="moveBy(1)"
          @close="closeLog"
        />
      </SplitterPanel>
    </Splitter>
  </div>
</template>

<style scoped>
/* Wide page: the view fills the content area (route meta fullBleed), and the
   table and the detail panel scroll on their own. */
.logs-view {
  display: flex;
  flex-direction: column;
  min-height: 0;
  padding: 32px 32px 24px;
}

.logs-split {
  flex: 1;
  min-height: 0;
  overflow: hidden;
  border-radius: var(--app-radius);
}

.table-pane,
.detail-pane {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}

.table-pane > *,
.detail-pane > * {
  flex: 1;
  min-height: 0;
}

.detail-pane {
  background: var(--app-panel);
}

/* No open entry: the table takes the whole width. */
.mode-list > .table-pane {
  flex-basis: 100% !important;
}

.mode-list > .detail-pane,
.mode-list > :deep(.p-splitter-gutter) {
  display: none;
}

/* Narrow page with an open entry: the panel replaces the table. */
.mode-detail > .detail-pane {
  flex-basis: 100% !important;
}

.mode-detail > .table-pane,
.mode-detail > :deep(.p-splitter-gutter) {
  display: none;
}

/* Narrow page: natural height, the page scrolls. */
.logs-view.narrow {
  flex: 0 0 auto;
}

.narrow .logs-split {
  flex: 0 0 auto;
  overflow: visible;
}

.narrow .table-pane,
.narrow .detail-pane {
  overflow: visible;
}

@media (max-width: 900px) {
  .logs-view {
    padding: 20px 16px 32px;
  }
}
</style>
