<script setup lang="ts">
/**
 * The loaded log rows, newest first, with "Load more". Each row opens its entry:
 * a click anywhere on it, or Enter on its focusable Time button.
 */
import { computed, nextTick, ref, watch } from 'vue'
import Button from 'primevue/button'
import Column from 'primevue/column'
import DataTable, { type DataTableRowClickEvent } from 'primevue/datatable'
import Tag from 'primevue/tag'

import EmptyState from '@/components/EmptyState.vue'
import type { CallLog } from '@/api/types'
import { durationLabel, statusSeverity } from '@/utils/callLog'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  rows: CallLog[]
  loading: boolean
  loadingMore: boolean
  count: number
  countCapped: boolean
  hasMore: boolean
  selectedId: number | null
  /** Detail panel open beside the table: fewer, tighter columns, no horizontal scroll. */
  compact?: boolean
}>()

const emit = defineEmits<{ open: [id: number]; loadMore: [] }>()

const root = ref<HTMLElement | null>(null)

const countLabel = computed(
  () => `${props.countCapped ? '10 000+' : props.count.toLocaleString('en')} results`,
)

function rowClass(row: CallLog): string | undefined {
  return row.id === props.selectedId ? 'row-selected' : undefined
}

function onRowClick(event: DataTableRowClickEvent<CallLog>) {
  emit('open', event.data.id)
}

// Keyboard navigation in the detail panel: keep the selected row in sight.
watch(
  () => props.selectedId,
  async (id) => {
    if (id === null) return
    await nextTick()
    root.value?.querySelector(`[data-log-id="${id}"]`)?.scrollIntoView({ block: 'nearest' })
  },
)
</script>

<template>
  <div ref="root" :class="['logs-table', { compact }]">
    <div class="table-head" aria-live="polite">{{ countLabel }}</div>

    <DataTable
      :value="rows"
      :loading="loading"
      data-key="id"
      row-hover
      scrollable
      scroll-height="flex"
      :row-class="rowClass"
      class="table"
      @row-click="onRowClick"
    >
      <template #empty>
        <EmptyState icon="pi-list" title="No calls found" description="No recorded call matches these filters." />
      </template>
      <Column header="Time" style="min-width: 150px">
        <template #body="{ data }">
          <button
            type="button"
            class="row-open"
            :data-log-id="data.id"
            :aria-current="data.id === selectedId ? 'true' : undefined"
            @click="emit('open', data.id)"
          >
            {{ formatDateTime(data.created_at) }}
          </button>
        </template>
      </Column>
      <Column v-if="!compact" header="Instance" style="min-width: 100px">
        <template #body="{ data }">
          <span class="ellipsis" :title="data.instance_name">{{ data.instance_name }}</span>
        </template>
      </Column>
      <Column header="App" style="min-width: 80px">
        <template #body="{ data }">
          <span class="ellipsis" :title="data.app_name">{{ data.app_name }}</span>
        </template>
      </Column>
      <Column v-if="!compact" header="Key" style="min-width: 90px">
        <template #body="{ data }"><span class="mono">{{ data.key_prefix }}</span></template>
      </Column>
      <Column header="Model" style="min-width: 100px">
        <template #body="{ data }">
          <span class="mono ellipsis" :title="data.model">{{ data.model }}</span>
        </template>
      </Column>
      <Column field="method" header="Method" style="min-width: 80px" />
      <Column header="Status" style="width: 90px">
        <template #body="{ data }">
          <Tag :value="String(data.status)" :severity="statusSeverity(data.status)" />
        </template>
      </Column>
      <Column header="Duration" style="width: 100px">
        <template #body="{ data }">{{ durationLabel(data) }}</template>
      </Column>
    </DataTable>

    <div v-if="hasMore" class="more">
      <Button
        label="Load more"
        severity="secondary"
        outlined
        :loading="loadingMore"
        @click="emit('loadMore')"
      />
    </div>
  </div>
</template>

<style scoped>
.logs-table {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}

.table-head {
  flex-shrink: 0;
  padding: 12px 20px;
  font-size: 0.875rem;
  font-weight: 500;
  color: var(--app-muted);
  border-bottom: 1px solid var(--app-border);
}

.table {
  flex: 1;
  min-height: 0;
}

.more {
  flex-shrink: 0;
  display: flex;
  justify-content: center;
  padding: 12px;
  border-top: 1px solid var(--app-border);
}

:deep(.p-datatable-tbody > tr) {
  cursor: pointer;
}

/* Above PrimeVue's `.p-datatable-hoverable .p-datatable-tbody > tr:not(…):hover`
   (0,4,1): the selected row keeps its colour while hovered. */
.logs-table :deep(.p-datatable-hoverable .p-datatable-tbody > tr.row-selected),
.logs-table :deep(.p-datatable-hoverable .p-datatable-tbody > tr.row-selected:hover) {
  background: var(--p-highlight-background);
  color: var(--p-highlight-color);
}

/* Cells are capped and end with an ellipsis (the full text is in the title tooltip). */
.ellipsis {
  display: block;
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* Detail panel open (~1000 px for the table at a 1280 px viewport): Time,
   App, Model, Method, Status and Duration fit without a horizontal scrollbar. */
.compact .ellipsis {
  max-width: 130px;
}

.row-open {
  padding: 0;
  border: 0;
  border-radius: 4px;
  font: inherit;
  color: inherit;
  text-align: left;
  white-space: nowrap;
  background: none;
  cursor: pointer;
  /* Clear of the sticky header when scrolled into view. */
  scroll-margin-top: 48px;
}

.row-open:focus-visible {
  outline: 2px solid var(--p-primary-color);
  outline-offset: 2px;
}
</style>
