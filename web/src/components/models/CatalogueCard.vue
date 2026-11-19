<script setup lang="ts">
/**
 * Full Odoo model catalogue of an instance, collapsed by default: readable by
 * any role, managed by admins (synchronise, add/delete manual models,
 * allow or remove models for apps, singly or in bulk).
 */
import { computed, reactive, ref, watch } from 'vue'
import { FilterMatchMode } from '@primevue/core/api'
import Button from 'primevue/button'
import Column from 'primevue/column'
import DataTable from 'primevue/datatable'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Message from 'primevue/message'
import Panel from 'primevue/panel'
import Tag from 'primevue/tag'
import ToggleSwitch from 'primevue/toggleswitch'

import EmptyState from '@/components/EmptyState.vue'
import { modelsApi } from '@/api/instances'
import type { CatalogueModel } from '@/api/types'
import { pattern, required, useValidation, type Rules } from '@/composables/useValidation'
import { notifyError } from '@/utils/errors'
import { confirmAction, notify } from '@/utils/feedback'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  instanceId: number
  isAdmin: boolean
  models: CatalogueModel[]
  loading: boolean
  syncedAt: string | null
  syncError: string | null
}>()
const emit = defineEmits<{ synced: []; changed: [] }>()

// Same pattern as the API (technical model name, e.g. "res.partner").
const MODEL_PATTERN = /^[a-z0-9_]+(\.[a-z0-9_]+)*$/
// Allowing more models than this at once asks for confirmation.
const BULK_ALLOW_CONFIRM = 50

const syncing = ref(false)
const allowedOnly = ref(false)
const selection = ref<CatalogueModel[]>([])
const updatingAllowed = ref(false)
const filters = ref({ global: { value: null as string | null, matchMode: FilterMatchMode.CONTAINS } })

const addDialog = ref(false)
const adding = ref(false)
const form = reactive({ model: '', name: '' })
const { errors, validate, validateField, clear } = useValidation(
  (): Rules<'model'> => ({
    model: [
      required(() => form.model.trim(), 'Technical name is required'),
      pattern(
        () => form.model.trim(),
        MODEL_PATTERN,
        'Lowercase letters, digits and underscores, separated by dots (e.g. res.partner)',
      ),
    ],
  }),
)

const visibleModels = computed(() =>
  allowedOnly.value ? props.models.filter((m) => m.is_allowed) : props.models,
)

const lastSync = computed(() => (props.syncedAt ? formatDateTime(props.syncedAt) : 'Never'))

// Hidden rows must never stay selected: any change of the visible set clears it.
watch([allowedOnly, () => filters.value.global.value], () => {
  selection.value = []
})

async function sync() {
  syncing.value = true
  try {
    const result = await modelsApi.sync(props.instanceId)
    notify.success(
      `Synchronised: ${result.added} added, ${result.updated} updated, ` +
        `${result.unavailable} unavailable (${result.total} total)`,
    )
    emit('synced')
  } catch (error) {
    // 502/504: the detail names the Odoo failure. The instance carries the stored error.
    notifyError(error)
    emit('synced')
  } finally {
    syncing.value = false
  }
}

function openAdd() {
  form.model = ''
  form.name = ''
  clear()
  addDialog.value = true
}

async function submitAdd() {
  if (!validate()) return
  adding.value = true
  try {
    const name = form.name.trim()
    await modelsApi.add(props.instanceId, {
      model: form.model.trim(),
      ...(name ? { name } : {}),
    })
    notify.success('Model added')
    addDialog.value = false
    emit('changed')
  } catch (error) {
    // 409 duplicate, 422 pattern: the API message says which.
    notifyError(error)
  } finally {
    adding.value = false
  }
}

async function removeModel(model: CatalogueModel) {
  const keyCount = model.key_count ?? 0
  const keyNote = keyCount > 0 ? ` ${keyCount} key(s) have rights on it and will lose them.` : ''
  const confirmed = await confirmAction({
    header: 'Delete model',
    message: `Delete the model "${model.model}" from the catalogue?${keyNote}`,
    acceptLabel: 'Delete',
  })
  if (!confirmed) return
  try {
    await modelsApi.remove(props.instanceId, model.id)
    selection.value = selection.value.filter((m) => m.id !== model.id)
    notify.success('Model deleted')
    emit('changed')
  } catch (error) {
    notifyError(error)
  }
}

async function setAllowed(allowed: boolean, rows?: CatalogueModel[]) {
  const picked = rows ?? selection.value
  if (!picked.length) return
  if (allowed && picked.length > BULK_ALLOW_CONFIRM) {
    const confirmed = await confirmAction({
      header: 'Allow models',
      message: `Allow ${picked.length} models for apps? Apps can then be granted rights on all of them.`,
      acceptLabel: 'Allow',
    })
    if (!confirmed) return
  }
  if (!allowed) {
    // Models, not keys: key_count is per model, so one key counts once per model.
    const withRights = picked.filter((m) => m.is_allowed && (m.key_count ?? 0) > 0).length
    if (withRights) {
      const confirmed = await confirmAction({
        header: 'Withdraw models',
        message:
          `Withdraw ${picked.length} model(s)? Keys hold rights on ${withRights} of them: ` +
          'those rights become inactive until the model is allowed again.',
        acceptLabel: 'Withdraw',
      })
      if (!confirmed) return
    }
  }
  updatingAllowed.value = true
  try {
    const result = await modelsApi.setAllowed(
      props.instanceId,
      picked.map((m) => m.id),
      allowed,
    )
    notify.success(`${result.updated} model(s) ${allowed ? 'allowed' : 'withdrawn'}`)
    selection.value = []
    emit('changed')
  } catch (error) {
    notifyError(error)
  } finally {
    updatingAllowed.value = false
  }
}

// Models reloaded by the parent: drop selections of rows that no longer exist.
watch(
  () => props.models,
  () => {
    selection.value = []
  },
)
</script>

<template>
  <Panel toggleable collapsed class="catalogue">
    <template #header>
      <h2 class="catalogue-title">
        Odoo model catalogue <span class="count">{{ models.length }}</span>
        <Tag
          v-if="syncError"
          severity="warn"
          icon="pi pi-exclamation-triangle"
          value="Sync failed"
          class="sync-failed"
          :title="`Last synchronisation failed: ${syncError}`"
        />
      </h2>
    </template>
    <template #icons>
      <div v-if="isAdmin" class="header-actions">
        <Button
          icon="pi pi-plus"
          label="Add manual model"
          size="small"
          severity="secondary"
          outlined
          @click="openAdd"
        />
        <Button
          icon="pi pi-sync"
          label="Synchronise"
          size="small"
          :loading="syncing"
          @click="sync"
        />
      </div>
    </template>

    <div class="sync-status">
      <span class="muted">Last synchronised: {{ lastSync }}</span>
      <Message v-if="syncError" severity="warn" size="small" :closable="false">
        Last synchronisation failed: {{ syncError }}
      </Message>
    </div>

    <EmptyState
      v-if="!loading && !models.length"
      icon="pi-database"
      title="No model yet"
      :description="
        isAdmin
          ? 'Synchronise the catalogue from Odoo, or add a model by hand.'
          : 'An admin has not synchronised the catalogue yet.'
      "
    />

    <template v-else>
      <div class="filter-bar">
        <InputText
          v-model="filters.global.value"
          placeholder="Filter by name or label"
          aria-label="Filter models by technical name or label"
          autocomplete="off"
          class="filter-input"
        />
        <label class="allowed-toggle">
          <ToggleSwitch v-model="allowedOnly" input-id="models-allowed-only" />
          <span>Allowed only</span>
        </label>
        <template v-if="isAdmin">
          <Button
            :label="`Allow selected (${selection.length})`"
            size="small"
            severity="secondary"
            outlined
            :disabled="!selection.length"
            :loading="updatingAllowed"
            @click="setAllowed(true)"
          />
          <Button
            :label="`Withdraw selected (${selection.length})`"
            size="small"
            severity="danger"
            outlined
            :disabled="!selection.length"
            :loading="updatingAllowed"
            @click="setAllowed(false)"
          />
        </template>
      </div>
      <DataTable
        :value="visibleModels"
        v-model:selection="selection"
        data-key="id"
        :loading="loading"
        v-model:filters="filters"
        :global-filter-fields="['model', 'name']"
        paginator
        :rows="50"
        :row-class="(data: CatalogueModel) => (data.is_available ? '' : 'row-unavailable')"
      >
        <template #empty>No model matches the filter.</template>
        <Column v-if="isAdmin" selection-mode="multiple" style="width: 48px">
          <template #header><span class="sr-only">Select</span></template>
        </Column>
        <Column field="model" header="Technical name" style="min-width: 220px">
          <template #body="{ data }">
            <span class="mono primary">{{ data.model }}</span>
          </template>
        </Column>
        <Column field="name" header="Label" header-class="hide-sm" body-class="hide-sm">
          <template #body="{ data }">{{ data.name ?? '—' }}</template>
        </Column>
        <Column field="source" header="Source" style="width: 110px">
          <template #body="{ data }">
            <Tag
              :value="data.source"
              :severity="data.source === 'sync' ? 'secondary' : 'info'"
            />
          </template>
        </Column>
        <Column header="Status" style="width: 140px">
          <template #body="{ data }">
            <Tag
              v-if="!data.is_available"
              value="unavailable"
              severity="warn"
            />
            <Tag v-else value="available" severity="success" />
          </template>
        </Column>
        <Column header="Allowed for apps" style="width: 160px">
          <template #body="{ data }">
            <Tag v-if="data.is_allowed" value="allowed" severity="success" />
            <span v-else class="muted">—</span>
          </template>
        </Column>
        <Column
          v-if="isAdmin"
          header-class="col-actions"
          body-class="col-actions"
          style="width: 200px"
        >
          <template #header><span class="sr-only">Actions</span></template>
          <template #body="{ data }">
            <Button
              :label="data.is_allowed ? 'Remove' : 'Allow'"
              :aria-label="`${data.is_allowed ? 'Remove' : 'Allow'} ${data.model}`"
              size="small"
              :severity="data.is_allowed ? 'danger' : 'secondary'"
              text
              :disabled="updatingAllowed"
              @click="setAllowed(!data.is_allowed, [data as CatalogueModel])"
            />
            <Button
              v-if="data.source === 'manual'"
              icon="pi pi-trash"
              :aria-label="`Delete ${data.model}`"
              severity="danger"
              text
              rounded
              @click="removeModel(data as CatalogueModel)"
            />
          </template>
        </Column>
      </DataTable>
    </template>

    <Dialog
      v-model:visible="addDialog"
      header="Add manual model"
      modal
      :draggable="false"
      :style="{ width: '460px', maxWidth: 'calc(100vw - 32px)' }"
    >
      <form novalidate @submit.prevent="submitAdd">
        <div class="field">
          <label for="model-technical-name">Technical name</label>
          <InputText
            id="model-technical-name"
            v-model="form.model"
            placeholder="res.partner"
            autocomplete="off"
            :invalid="!!errors.model"
            fluid
            @blur="validateField('model')"
          />
          <Message v-if="errors.model" severity="error" size="small" variant="simple">
            {{ errors.model }}
          </Message>
        </div>
        <div class="field">
          <label for="model-label">Label (optional)</label>
          <InputText id="model-label" v-model="form.name" autocomplete="off" fluid />
        </div>
        <button type="submit" hidden />
      </form>
      <template #footer>
        <Button label="Cancel" severity="secondary" outlined @click="addDialog = false" />
        <Button label="Add" :loading="adding" @click="submitAdd" />
      </template>
    </Dialog>
  </Panel>
</template>

<style scoped>
/* Same title style as the other panels (.panel-header h2). */
.catalogue-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 1.05rem;
  font-weight: 600;
}

/* Title left; buttons and toggler on one row (wrapping only on small screens). */
.catalogue :deep(.p-panel-header) {
  flex-wrap: wrap;
  gap: 12px;
}

.catalogue :deep(.p-panel-header-actions) {
  display: flex;
  flex-wrap: nowrap;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}

.header-actions {
  display: flex;
  flex-wrap: nowrap;
  gap: 8px;
}

.sync-status {
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: flex-start;
}

.filter-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  border-bottom: 1px solid var(--app-border);
}

.allowed-toggle {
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

:deep(.row-unavailable) {
  opacity: 0.55;
}
</style>
