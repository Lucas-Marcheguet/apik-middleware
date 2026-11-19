<script setup lang="ts">
/**
 * Rights of one API key per model (read / create / write / unlink).
 * Rows: every model the instance allows, plus models where the key still
 * holds rights but that the instance has withdrawn (shown greyed, locked).
 */
import { computed, ref, watch } from 'vue'
import { FilterMatchMode } from '@primevue/core/api'
import Button from 'primevue/button'
import Checkbox from 'primevue/checkbox'
import Column from 'primevue/column'
import DataTable from 'primevue/datatable'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Message from 'primevue/message'
import Tag from 'primevue/tag'
import ToggleSwitch from 'primevue/toggleswitch'

import { modelsApi, permissionsApi } from '@/api/instances'
import type { ApiKey, KeyPermission, Right } from '@/api/types'
import { notifyError } from '@/utils/errors'
import { notify } from '@/utils/feedback'

const props = defineProps<{ instanceId: number; appId: number; apiKey: ApiKey }>()
const emit = defineEmits<{ saved: [] }>()
const visible = defineModel<boolean>({ required: true })

const RIGHTS: { value: Right; label: string }[] = [
  { value: 'read', label: 'Read' },
  { value: 'create', label: 'Create' },
  { value: 'write', label: 'Write' },
  { value: 'unlink', label: 'Unlink' },
]

interface Row {
  model_id: number
  model: string
  name: string | null
  is_available: boolean
  is_allowed: boolean
  rights: Right[]
}

const rows = ref<Row[]>([])
const loading = ref(false)
const saving = ref(false)
/** True only when both requests succeeded: Save must never send an unloaded state. */
const loaded = ref(false)
const grantedOnly = ref(true)
/** Models edited in this session stay listed even when emptied. */
const touched = ref<Set<number>>(new Set())
const filters = ref({ global: { value: null as string | null, matchMode: FilterMatchMode.CONTAINS } })

const readOnly = computed(() => props.apiKey.revoked_at !== null)

const visibleRows = computed(() =>
  grantedOnly.value
    ? rows.value.filter((r) => r.rights.length > 0 || touched.value.has(r.model_id))
    : rows.value,
)

const emptyMessage = computed(() => {
  if (loading.value) return ''
  // No row at all: the instance allows no model and the key holds no inactive right.
  if (loaded.value && rows.value.length === 0) {
    return 'The instance does not allow any model for apps yet. An instance admin can allow models in the Models tab.'
  }
  if (rows.value.length > 0 && visibleRows.value.length === 0) {
    return 'This key has no rights yet. Turn off "Show only granted models" to grant some.'
  }
  return 'No model to show.'
})

/** Ids of the models the instance allowed when the dialog loaded. */
let loadedAllowedIds = new Set<number>()
let loadSeq = 0

function allowedIds(catalogue: { id: number; is_allowed: boolean }[]): Set<number> {
  return new Set(catalogue.filter((m) => m.is_allowed).map((m) => m.id))
}

function sameIds(a: Set<number>, b: Set<number>): boolean {
  return a.size === b.size && [...a].every((id) => b.has(id))
}

async function load() {
  const seq = ++loadSeq
  loading.value = true
  loaded.value = false
  rows.value = []
  touched.value = new Set()
  filters.value.global.value = null
  grantedOnly.value = true
  try {
    const [catalogue, permissions] = await Promise.all([
      modelsApi.list(props.instanceId),
      permissionsApi.get(props.instanceId, props.appId, props.apiKey.id),
    ])
    if (seq !== loadSeq) return
    rows.value = buildRows(catalogue, permissions)
    loadedAllowedIds = allowedIds(catalogue)
    loaded.value = true
  } catch (error) {
    if (seq === loadSeq) notifyError(error)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

function buildRows(
  catalogue: { id: number; model: string; name: string | null; is_available: boolean; is_allowed: boolean }[],
  permissions: KeyPermission[],
): Row[] {
  const granted = new Map(permissions.map((p) => [p.model_id, p]))
  const result: Row[] = []
  const seen = new Set<number>()
  for (const m of catalogue) {
    const perm = granted.get(m.id)
    if (!m.is_allowed && !perm) continue
    seen.add(m.id)
    result.push({
      model_id: m.id,
      model: m.model,
      name: m.name,
      is_available: m.is_available,
      is_allowed: m.is_allowed,
      rights: perm ? [...perm.rights] : [],
    })
  }
  // Rights on a model missing from the catalogue answer: keep them visible.
  for (const p of permissions) {
    if (seen.has(p.model_id)) continue
    result.push({
      model_id: p.model_id,
      model: p.model,
      name: null,
      is_available: p.is_available,
      is_allowed: p.is_allowed,
      rights: [...p.rights],
    })
  }
  return result.sort((a, b) => a.model.localeCompare(b.model))
}

function setRights(row: Row, rights: Right[]) {
  row.rights = rights
  touched.value = new Set(touched.value).add(row.model_id)
}

async function save() {
  if (!loaded.value) return
  saving.value = true
  try {
    // The body is built from the allow-list seen at load time: if an admin
    // changed it since, sending would clear or refuse rights the user never saw.
    const catalogue = await modelsApi.list(props.instanceId)
    if (!sameIds(allowedIds(catalogue), loadedAllowedIds)) {
      notify.warn(
        'The models allowed by the instance changed: the rights have been reloaded, please review them and save again.',
      )
      await load()
      return
    }
    // Allowed models only (empty lists included): the API refuses the others.
    const body = rows.value
      .filter((r) => r.is_allowed)
      .map((r) => ({ model_id: r.model_id, rights: [...r.rights] }))
    await permissionsApi.replace(props.instanceId, props.appId, props.apiKey.id, body)
    notify.success('Rights saved')
    emit('saved')
    visible.value = false
  } catch (error) {
    notifyError(error)
  } finally {
    saving.value = false
  }
}

watch(
  visible,
  (open) => {
    if (open) load()
  },
  { immediate: true },
)
</script>

<template>
  <Dialog
    v-model:visible="visible"
    :header="`Rights of key ${apiKey.prefix}…`"
    modal
    :draggable="false"
    :style="{ width: '880px', maxWidth: 'calc(100vw - 32px)' }"
  >
    <Message severity="info" :closable="false" class="limit">
      Rights apply to the model called. A key with write or create on a model can also change related
      records through that model's values, and a key with read can filter on other models' fields.
      Odoo's own access rights for the instance's Odoo user remain the outer limit: keep that user's
      rights minimal.
    </Message>
    <Message v-if="readOnly" severity="warn" :closable="false" class="limit">
      This key is revoked: its rights are read-only.
    </Message>

    <div class="filter-bar">
      <InputText
        v-model="filters.global.value"
        placeholder="Filter by name or label"
        aria-label="Filter models by technical name or label"
        autocomplete="off"
        class="filter-input"
      />
      <label class="granted-toggle">
        <ToggleSwitch v-model="grantedOnly" input-id="rights-granted-only" />
        <span>Show only granted models</span>
      </label>
    </div>

    <DataTable
      :value="visibleRows"
      data-key="model_id"
      :loading="loading"
      v-model:filters="filters"
      :global-filter-fields="['model', 'name']"
      paginator
      :rows="50"
      :row-class="(data: Row) => (data.is_allowed && data.is_available ? '' : 'row-inactive')"
    >
      <template #empty>{{ emptyMessage }}</template>
      <Column field="model" header="Technical name" style="min-width: 220px">
        <template #body="{ data }">
          <span class="mono primary">{{ data.model }}</span>
          <div class="tags">
            <Tag v-if="!data.is_allowed" value="not allowed by the instance" severity="warn" />
            <Tag v-if="!data.is_available" value="unavailable" severity="warn" />
          </div>
        </template>
      </Column>
      <Column field="name" header="Label" header-class="hide-sm" body-class="hide-sm">
        <template #body="{ data }">{{ data.name ?? '—' }}</template>
      </Column>
      <Column v-for="right in RIGHTS" :key="right.value" :header="right.label" style="width: 90px">
        <template #body="{ data }">
          <Checkbox
            :model-value="(data as Row).rights"
            :value="right.value"
            :input-id="`right-${data.model_id}-${right.value}`"
            :aria-label="`${right.label} on ${data.model}`"
            :disabled="readOnly || !data.is_allowed"
            @update:model-value="setRights(data as Row, $event as Right[])"
          />
        </template>
      </Column>
    </DataTable>

    <template #footer>
      <Button
        :label="readOnly ? 'Close' : 'Cancel'"
        severity="secondary"
        outlined
        @click="visible = false"
      />
      <Button v-if="!readOnly" label="Save" icon="pi pi-check" :loading="saving" :disabled="loading || !loaded" @click="save" />
    </template>
  </Dialog>
</template>

<style scoped>
.limit {
  margin-bottom: 16px;
}

.filter-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--app-border);
}

.granted-toggle {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: var(--p-text-color);
}

.filter-input {
  flex: 1 1 240px;
  width: 100%;
  max-width: 360px;
}

.tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 4px;
}

:deep(.row-inactive) {
  opacity: 0.55;
}
</style>
