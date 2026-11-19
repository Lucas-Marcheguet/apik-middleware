<script setup lang="ts">
/** Pick available, not-yet-allowed catalogue models and allow them in one call. */
import { computed, ref, watch } from 'vue'
import Button from 'primevue/button'
import Column from 'primevue/column'
import DataTable from 'primevue/datatable'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'

import { modelsApi } from '@/api/instances'
import type { CatalogueModel } from '@/api/types'
import { notifyError } from '@/utils/errors'
import { confirmAction, notify } from '@/utils/feedback'

const props = defineProps<{ instanceId: number; models: CatalogueModel[] }>()
const visible = defineModel<boolean>('visible', { required: true })
const emit = defineEmits<{ changed: [] }>()

// Allowing more models than this at once asks for confirmation.
const BULK_ALLOW_CONFIRM = 50

const search = ref('')
const selection = ref<CatalogueModel[]>([])
const saving = ref(false)

// Models that can still be allowed, whatever the search.
const eligible = computed(() => props.models.filter((m) => m.is_available && !m.is_allowed))
const candidates = computed(() => {
  const needle = search.value.trim().toLowerCase()
  if (!needle) return eligible.value
  return eligible.value.filter(
    (m) => m.model.toLowerCase().includes(needle) || (m.name ?? '').toLowerCase().includes(needle),
  )
})

// The selection survives searches (rows hidden by a search stay picked); only
// entries that stopped being candidates (models changed under us) are dropped.
watch(eligible, (list) => {
  const ids = new Set(list.map((m) => m.id))
  const kept = selection.value.filter((m) => ids.has(m.id))
  if (kept.length !== selection.value.length) selection.value = kept
})
watch(visible, (open) => {
  if (open) {
    search.value = ''
    selection.value = []
  }
})

// PrimeVue emits row-(un)select-all and then update:selection with the visible rows
// only (or []). A single-row toggle already emits the full selection, hidden picks
// included. So remember which header action ran and merge it with the hidden picks.
let headerToggle: 'all' | 'none' | null = null
function onUpdateSelection(next: CatalogueModel[]) {
  const visibleIds = new Set(candidates.value.map((m) => m.id))
  const hidden = selection.value.filter((m) => !visibleIds.has(m.id))
  if (headerToggle === 'all') selection.value = [...hidden, ...candidates.value]
  else if (headerToggle === 'none') selection.value = hidden
  else selection.value = next
  headerToggle = null
}

async function allow() {
  const picked = selection.value
  if (!picked.length) return
  if (picked.length > BULK_ALLOW_CONFIRM) {
    const confirmed = await confirmAction({
      header: 'Allow models',
      message: `Allow ${picked.length} models for apps? Apps can then be granted rights on all of them.`,
      acceptLabel: 'Allow',
    })
    if (!confirmed) return
  }
  saving.value = true
  try {
    const result = await modelsApi.setAllowed(
      props.instanceId,
      picked.map((m) => m.id),
      true,
    )
    notify.success(`${result.updated} model(s) allowed`)
    visible.value = false
    emit('changed')
  } catch (error) {
    notifyError(error)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Dialog
    v-model:visible="visible"
    header="Add models"
    modal
    :draggable="false"
    :style="{ width: '640px', maxWidth: 'calc(100vw - 32px)' }"
  >
    <InputText
      v-model="search"
      placeholder="Search by name or label"
      aria-label="Search models by technical name or label"
      autocomplete="off"
      fluid
    />
    <DataTable
      :selection="selection"
      :value="candidates"
      data-key="id"
      scrollable
      scroll-height="320px"
      class="candidates"
      @update:selection="onUpdateSelection"
      @row-select-all="headerToggle = 'all'"
      @row-unselect-all="headerToggle = 'none'"
    >
      <template #empty>No available model left to allow.</template>
      <Column selection-mode="multiple" style="width: 48px">
        <template #header><span class="sr-only">Select</span></template>
      </Column>
      <Column field="model" header="Technical name">
        <template #body="{ data }"><span class="mono primary">{{ data.model }}</span></template>
      </Column>
      <Column field="name" header="Label" header-class="hide-sm" body-class="hide-sm">
        <template #body="{ data }">{{ data.name ?? '—' }}</template>
      </Column>
    </DataTable>
    <template #footer>
      <Button label="Cancel" severity="secondary" outlined @click="visible = false" />
      <span class="selected-count" aria-live="polite">{{ selection.length }} selected</span>
      <Button
        :label="`Allow ${selection.length} models`"
        :disabled="!selection.length"
        :loading="saving"
        @click="allow"
      />
    </template>
  </Dialog>
</template>

<style scoped>
.candidates {
  margin-top: 12px;
}
.selected-count {
  margin-right: auto;
  color: var(--p-text-muted-color);
  font-size: 0.875rem;
}
</style>
