<script setup lang="ts">
/**
 * Filters of the Logs page and the CSV export. Every filter lives in the route
 * query: it is read from `route.query` and written with `router.replace`, so a
 * view can be shared and no history entry is added per change.
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Button from 'primevue/button'
import DatePicker from 'primevue/datepicker'
import InputText from 'primevue/inputtext'
import MultiSelect from 'primevue/multiselect'
import Select from 'primevue/select'

import { logsApi } from '@/api/instances'
import { useWorkspaceStore } from '@/stores/workspace'
import {
  DEFAULT_LOG_PERIOD,
  LOG_PERIODS,
  apiFiltersOf,
  parseLogsQuery,
  patchQuery,
  type LogPeriod,
  type LogsExtraApp,
  type QueryPatch,
} from '@/utils/callLog'
import { isAbortError, notifyError } from '@/utils/errors'
import { confirmAction } from '@/utils/feedback'

const props = defineProps<{ countCapped: boolean; extraApps: LogsExtraApp[] }>()

const route = useRoute()
const router = useRouter()
const workspace = useWorkspaceStore()

type PeriodChoice = LogPeriod | 'custom'
type StatusChoice = 'all' | 'success' | 'error'

const PERIOD_OPTIONS: { label: string; value: PeriodChoice }[] = [
  ...LOG_PERIODS.map((p) => ({ label: p.label, value: p.value as PeriodChoice })),
  { label: 'Custom', value: 'custom' },
]
const STATUSES: { label: string; value: StatusChoice }[] = [
  { label: 'All', value: 'all' },
  { label: 'Success', value: 'success' },
  { label: 'Error', value: 'error' },
]
const SEARCH_DEBOUNCE_MS = 300

const state = computed(() => parseLogsQuery(route.query))

function update(patch: QueryPatch) {
  void router.replace({ query: patchQuery(route.query, patch) })
}

// ---------------------------------------------------------------- instance / app

const instanceOptions = computed(() => {
  const options = workspace.groups.map((g) => ({ label: g.instance.name, value: g.instance.id }))
  // An id from the URL that is not (or no longer) visible keeps a readable label.
  for (const id of state.value.instanceIds) {
    if (!options.some((o) => o.value === id)) options.push({ label: `Instance #${id}`, value: id })
  }
  return options
})

interface AppOption {
  label: string
  value: number
  instanceId: number | null
  instanceName: string
}

/** Every app the filter can offer, by instance then name. */
const allApps = computed<AppOption[]>(() => {
  const options: AppOption[] = []
  for (const g of workspace.groups) {
    for (const app of g.apps) {
      options.push({ label: app.name, value: app.id, instanceId: g.instance.id, instanceName: g.instance.name })
    }
  }
  const known = new Set(options.map((o) => o.value))
  for (const extra of props.extraApps) {
    if (known.has(extra.id)) continue
    known.add(extra.id)
    const instanceName =
      workspace.groups.find((g) => g.instance.id === extra.instanceId)?.instance.name ?? ''
    options.push({ label: extra.name, value: extra.id, instanceId: extra.instanceId, instanceName })
  }
  return options
})

/** Narrowed by the chosen instances; the current app always stays selectable. */
const appOptions = computed<AppOption[]>(() => {
  const chosen = new Set(state.value.instanceIds)
  const options = allApps.value.filter(
    (o) => !chosen.size || o.instanceId === null || chosen.has(o.instanceId),
  )
  const current = state.value.appId
  if (current !== null && !options.some((o) => o.value === current)) {
    const known = allApps.value.find((o) => o.value === current)
    options.push(known ?? { label: `App #${current}`, value: current, instanceId: null, instanceName: '' })
  }
  return options
})

const showInstanceNames = computed(() => {
  const chosen = state.value.instanceIds
  return chosen.length !== 1 && workspace.groups.length > 1
})

const instanceModel = computed<number[]>({
  get: () => state.value.instanceIds,
  set: (ids) => {
    const patch: QueryPatch = { instance: ids.map(String) }
    // Drop an app that is not on the chosen instances any more.
    const app = allApps.value.find((o) => o.value === state.value.appId)
    if (ids.length && app?.instanceId != null && !ids.includes(app.instanceId)) patch.app = null
    update(patch)
  },
})

const appModel = computed<number | null>({
  get: () => state.value.appId,
  set: (id) => update({ app: id === null || id === undefined ? null : String(id) }),
})

// ------------------------------------------------------------------ status / period

const statusModel = computed<StatusChoice>({
  get: () => state.value.status ?? 'all',
  set: (value) => update({ status: value === 'all' ? null : value }),
})

/** "Custom" picked, waiting for a range: the URL keeps the previous window meanwhile. */
const customPending = ref(false)
const customRange = ref<(Date | null)[] | null>(null)

const periodModel = computed<PeriodChoice>({
  get: () => (state.value.from !== null || customPending.value ? 'custom' : state.value.period),
  set: (value) => {
    if (value === 'custom') {
      customPending.value = true
      return
    }
    customPending.value = false
    update({ period: value === DEFAULT_LOG_PERIOD ? null : value, from: null, to: null })
  },
})

// The picker shows the URL's range (shared link, back button).
watch(
  () => [state.value.from, state.value.to] as const,
  ([from, to]) => {
    if (from === null) {
      customRange.value = null
      return
    }
    customPending.value = false
    customRange.value = [new Date(from), to === null ? null : new Date(to)]
  },
  { immediate: true },
)

/** Whole days, local time: the start's midnight to the end's last millisecond. */
function writeRange(start: Date, end: Date | null) {
  const from = new Date(start)
  from.setHours(0, 0, 0, 0)
  const to = new Date(end ?? start)
  to.setHours(23, 59, 59, 999)
  update({ from: from.toISOString(), to: to.toISOString(), period: null })
}

function onRangeChange(value: unknown) {
  const range = Array.isArray(value) ? (value as (Date | null)[]) : null
  customRange.value = range
  const [start, end] = range ?? []
  if (!start) {
    // Cleared: back to the period preset.
    customPending.value = false
    update({ from: null, to: null })
    return
  }
  if (end) writeRange(start, end)
}

/** Closed with only a start date: that single day. */
function onPickerHide() {
  const [start, end] = customRange.value ?? []
  if (start && !end) writeRange(start, null)
}

// --------------------------------------------------------------------- text inputs

const model = ref(state.value.model)
const method = ref(state.value.method)
const search = ref(state.value.q)

let timer: ReturnType<typeof setTimeout> | undefined

function scheduleTextUpdate() {
  clearTimeout(timer)
  timer = setTimeout(() => {
    timer = undefined
    update({ model: model.value.trim(), method: method.value.trim(), q: search.value.trim() })
  }, SEARCH_DEBOUNCE_MS)
}

// URL -> inputs (back button, shared link), unless the user is typing.
watch(
  () => [state.value.model, state.value.method, state.value.q] as const,
  ([m, me, q]) => {
    if (timer !== undefined) return
    if (m !== model.value.trim()) model.value = m
    if (me !== method.value.trim()) method.value = me
    if (q !== search.value.trim()) search.value = q
  },
)
onBeforeUnmount(() => clearTimeout(timer))

// ------------------------------------------------------------------------- export

const exporting = ref(false)

async function exportCsv() {
  if (props.countCapped) {
    const confirmed = await confirmAction({
      header: 'Large export',
      message: 'This export covers more than 10 000 rows and may be large. Export anyway?',
      acceptLabel: 'Export',
    })
    if (!confirmed) return
  }
  exporting.value = true
  try {
    await logsApi.export(apiFiltersOf(state.value))
  } catch (error) {
    // Closing the save dialog is not an error.
    if (!isAbortError(error)) notifyError(error)
  } finally {
    exporting.value = false
  }
}
</script>

<template>
  <div class="filter-bar">
    <MultiSelect
      v-model="instanceModel"
      :options="instanceOptions"
      option-label="label"
      option-value="value"
      placeholder="All instances"
      :max-selected-labels="2"
      filter
      aria-label="Instance"
      class="filter-select"
    />
    <Select
      v-model="appModel"
      :options="appOptions"
      option-label="label"
      option-value="value"
      placeholder="All apps"
      show-clear
      filter
      aria-label="App"
      class="filter-select"
    >
      <template #option="{ option }">
        <span class="app-option">
          <span>{{ option.label }}</span>
          <span v-if="showInstanceNames && option.instanceName" class="muted">{{ option.instanceName }}</span>
        </span>
      </template>
    </Select>
    <InputText
      v-model="model"
      placeholder="Model (e.g. res.partner)"
      aria-label="Model"
      class="filter-input"
      @update:model-value="scheduleTextUpdate"
    />
    <InputText
      v-model="method"
      placeholder="Method"
      aria-label="Method"
      class="filter-input narrow-input"
      @update:model-value="scheduleTextUpdate"
    />
    <Select
      v-model="statusModel"
      :options="STATUSES"
      option-label="label"
      option-value="value"
      aria-label="Status"
      class="filter-select narrow-select"
    />
    <Select
      v-model="periodModel"
      :options="PERIOD_OPTIONS"
      option-label="label"
      option-value="value"
      aria-label="Period"
      class="filter-select"
    />
    <DatePicker
      v-if="periodModel === 'custom'"
      :model-value="customRange"
      selection-mode="range"
      :manual-input="false"
      :max-date="new Date()"
      show-button-bar
      placeholder="Select a date range"
      aria-label="Custom date range"
      @update:model-value="onRangeChange"
      @hide="onPickerHide"
    />
    <InputText
      v-model="search"
      placeholder="Search…"
      aria-label="Search"
      class="filter-input"
      @update:model-value="scheduleTextUpdate"
    />
    <Button
      label="Export CSV"
      icon="pi pi-download"
      severity="secondary"
      outlined
      :loading="exporting"
      class="export"
      @click="exportCsv"
    />
  </div>
</template>

<style scoped>
.filter-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 16px;
}

.filter-select {
  min-width: 150px;
  max-width: 220px;
}

.narrow-select {
  min-width: 120px;
}

/* Compact bases: the whole bar, Export CSV included, fits one row from ~1200 px. */
.filter-input {
  flex: 1 1 160px;
  max-width: 240px;
}

.narrow-input {
  flex-basis: 110px;
  max-width: 160px;
}

/* Right-aligned at the end of the filter row. */
.export {
  flex: none;
  margin-left: auto;
}

.app-option {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
}
</style>
