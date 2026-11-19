<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import Avatar from 'primevue/avatar'
import Button from 'primevue/button'
import Column from 'primevue/column'
import DataTable, { type DataTableRowClickEvent } from 'primevue/datatable'
import Tag from 'primevue/tag'
import ToggleSwitch from 'primevue/toggleswitch'
import vTooltip from 'primevue/tooltip'

import AppFormDialog from '@/components/AppFormDialog.vue'
import EmptyState from '@/components/EmptyState.vue'
import { appsApi } from '@/api/instances'
import type { App } from '@/api/types'
import { useWorkspaceStore } from '@/stores/workspace'
import { notifyError } from '@/utils/errors'
import { confirmAction, notify } from '@/utils/feedback'
import { useInstanceContext } from './context'

const { instanceId, apps, isAdmin } = useInstanceContext()
const router = useRouter()
const workspace = useWorkspaceStore()

/** App ids whose active flag is being saved. */
const toggling = ref(new Set<number>())
const appDialog = ref(false)
const editingApp = ref<App | null>(null)

function openCreateApp() {
  editingApp.value = null
  appDialog.value = true
}

function openEditApp(app: App) {
  editingApp.value = app
  appDialog.value = true
}

function onAppSaved(saved: App) {
  notify.success(editingApp.value ? 'App updated' : 'App created')
  const index = apps.value.findIndex((a) => a.id === saved.id)
  if (index >= 0) apps.value.splice(index, 1, saved)
  else apps.value.push(saved)
  workspace.refresh()
}

async function toggleActive(app: App, isActive: boolean) {
  toggling.value.add(app.id)
  try {
    const saved = await appsApi.update(instanceId.value, app.id, { is_active: isActive })
    Object.assign(app, saved)
    notify.success(isActive ? `"${app.name}" enabled` : `"${app.name}" disabled`)
    workspace.refresh()
  } catch (error) {
    notifyError(error)
  } finally {
    toggling.value.delete(app.id)
  }
}

async function removeApp(app: App) {
  const confirmed = await confirmAction({
    header: 'Delete app',
    message: `Delete the app "${app.name}"? All its API keys are deleted with it.`,
    acceptLabel: 'Delete',
  })
  if (!confirmed) return
  try {
    await appsApi.remove(instanceId.value, app.id)
    apps.value = apps.value.filter((a) => a.id !== app.id)
    notify.success('App deleted')
    workspace.refresh()
  } catch (error) {
    notifyError(error)
  }
}

function openApp(app: App) {
  router.push({ name: 'app', params: { instanceId: instanceId.value, appId: app.id } })
}

function openLogs(app?: App) {
  router.push({
    name: 'logs',
    query: {
      instance: String(instanceId.value),
      ...(app ? { app: String(app.id) } : {}),
    },
  })
}

const onRowClick = (event: DataTableRowClickEvent<App>) => openApp(event.data)
const initial = (name: string) => name.charAt(0).toUpperCase()
</script>

<template>
  <section class="panel">
    <div class="panel-header">
      <h2>Apps <span class="count">{{ apps.length }}</span></h2>
      <div class="header-actions">
        <Button
          icon="pi pi-list"
          label="View logs"
          severity="secondary"
          outlined
          size="small"
          @click="openLogs()"
        />
        <Button
          v-if="isAdmin && apps.length"
          icon="pi pi-plus"
          label="New app"
          size="small"
          @click="openCreateApp"
        />
      </div>
    </div>

    <EmptyState
      v-if="!apps.length"
      icon="pi-th-large"
      title="No app yet"
      description="An app is a client of this instance. Each app gets its own API keys."
    >
      <Button v-if="isAdmin" icon="pi pi-plus" label="New app" @click="openCreateApp" />
    </EmptyState>

    <DataTable
      v-else
      :value="apps"
      data-key="id"
      sort-field="name"
      :sort-order="1"
      row-hover
      :row-class="() => 'clickable-row'"
      @row-click="onRowClick"
    >
      <Column field="name" header="App" sortable style="min-width: 200px">
        <template #body="{ data }">
          <div class="name-cell">
            <Avatar :label="initial(data.name)" class="entity-avatar" />
            <span class="primary">{{ data.name }}</span>
          </div>
        </template>
      </Column>
      <Column field="is_active" header="Status" sortable style="width: 120px">
        <template #body="{ data }">
          <!-- The click must not open the app (row click). -->
          <div class="status" @click.stop>
            <ToggleSwitch
              :model-value="data.is_active"
              :disabled="!isAdmin || toggling.has(data.id)"
              :aria-label="`App ${data.name} enabled`"
              @update:model-value="(value: boolean) => toggleActive(data as App, value)"
            />
            <Tag
              :value="data.is_active ? 'Enabled' : 'Disabled'"
              :severity="data.is_active ? 'success' : 'secondary'"
              class="hide-sm"
            />
          </div>
        </template>
      </Column>
      <Column header-class="col-actions" body-class="col-actions" style="width: 210px">
        <template #header><span class="sr-only">Actions</span></template>
        <template #body="{ data }">
          <div class="row-actions">
            <Button
              v-tooltip.top="'View logs'"
              icon="pi pi-list"
              aria-label="View logs"
              severity="secondary"
              text
              rounded
              @click.stop="openLogs(data as App)"
            />
            <Button
              v-tooltip.top="'API keys'"
              icon="pi pi-key"
              aria-label="API keys"
              severity="secondary"
              text
              rounded
              @click.stop="openApp(data as App)"
            />
            <Button
              v-if="isAdmin"
              v-tooltip.top="'Edit'"
              icon="pi pi-pencil"
              aria-label="Edit"
              severity="secondary"
              text
              rounded
              @click.stop="openEditApp(data as App)"
            />
            <Button
              v-if="isAdmin"
              v-tooltip.top="'Delete'"
              icon="pi pi-trash"
              aria-label="Delete"
              severity="danger"
              text
              rounded
              @click.stop="removeApp(data as App)"
            />
          </div>
        </template>
      </Column>
    </DataTable>
  </section>
  <AppFormDialog
    v-model="appDialog"
    :instance-id="instanceId"
    :app="editingApp"
    @saved="onAppSaved"
  />
</template>

<style scoped>
.header-actions {
  display: flex;
  gap: 8px;
}

.status {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  cursor: default;
}
</style>
