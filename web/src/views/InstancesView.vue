<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import Avatar from 'primevue/avatar'
import Button from 'primevue/button'
import Column from 'primevue/column'
import DataTable, { type DataTableRowClickEvent } from 'primevue/datatable'
import IconField from 'primevue/iconfield'
import InputIcon from 'primevue/inputicon'
import InputText from 'primevue/inputtext'
import Tag from 'primevue/tag'
import vTooltip from 'primevue/tooltip'

import EmptyState from '@/components/EmptyState.vue'
import InstanceFormDialog from '@/components/InstanceFormDialog.vue'
import PageHeader from '@/components/PageHeader.vue'
import { instancesApi } from '@/api/instances'
import type { Instance } from '@/api/types'
import { useWorkspaceStore } from '@/stores/workspace'
import { notifyError } from '@/utils/errors'
import { confirmAction, notify } from '@/utils/feedback'

const PAGE_SIZE = 10

const router = useRouter()
const workspace = useWorkspaceStore()

const instances = ref<Instance[]>([])
const loading = ref(false)
/** False until the first load ends: avoids flashing the empty state. */
const loaded = ref(false)
const search = ref('')

const dialogVisible = ref(false)
const editing = ref<Instance | null>(null)

const filtered = computed(() => {
  const term = search.value.trim().toLowerCase()
  if (!term) return instances.value
  return instances.value.filter((i) =>
    [i.name, i.odoo_db, i.url].some((value) => value.toLowerCase().includes(term)),
  )
})

async function load() {
  loading.value = true
  try {
    instances.value = await instancesApi.list()
  } catch (error) {
    notifyError(error)
  } finally {
    loading.value = false
    loaded.value = true
  }
}

function openCreate() {
  editing.value = null
  dialogVisible.value = true
}

function openEdit(instance: Instance) {
  editing.value = instance
  dialogVisible.value = true
}

function onSaved(saved: Instance) {
  notify.success(editing.value ? 'Instance updated' : 'Instance created')
  const index = instances.value.findIndex((i) => i.id === saved.id)
  if (index >= 0) instances.value.splice(index, 1, saved)
  else instances.value.push(saved)
  workspace.refresh()
}

async function remove(instance: Instance) {
  const confirmed = await confirmAction({
    header: 'Delete instance',
    message: `Delete the instance "${instance.name}"? Its apps must be deleted first.`,
    acceptLabel: 'Delete',
  })
  if (!confirmed) return
  try {
    await instancesApi.remove(instance.id)
    instances.value = instances.value.filter((i) => i.id !== instance.id)
    notify.success('Instance deleted')
    workspace.refresh()
  } catch (error) {
    notifyError(error)
  }
}

function open(event: DataTableRowClickEvent<Instance>) {
  router.push({ name: 'instance', params: { instanceId: event.data.id } })
}

const initial = (name: string) => name.charAt(0).toUpperCase()

onMounted(load)
</script>

<template>
  <div>
    <PageHeader title="Instances">
      <template #subtitle>Odoo databases that your apps reach through apik-middleware.</template>
      <template #actions>
        <Button icon="pi pi-plus" label="New instance" @click="openCreate" />
      </template>
    </PageHeader>

    <section class="panel">
      <EmptyState
        v-if="loaded && !instances.length"
        icon="pi-server"
        title="No instance yet"
        description="Connect a first Odoo instance: its URL, database and an Odoo API key."
      >
        <Button icon="pi pi-plus" label="New instance" @click="openCreate" />
      </EmptyState>

      <template v-else>
        <div class="toolbar">
          <IconField class="search">
            <InputIcon class="pi pi-search" />
            <InputText
              v-model="search"
              type="search"
              placeholder="Filter by name, database or URL"
              aria-label="Filter instances"
              fluid
            />
          </IconField>
          <span class="muted">
            {{ filtered.length }} / {{ instances.length }}
            {{ instances.length === 1 ? 'instance' : 'instances' }}
          </span>
        </div>
        <DataTable
          :value="filtered"
          data-key="id"
          :loading="loading"
          :paginator="filtered.length > PAGE_SIZE"
          :rows="PAGE_SIZE"
          sort-field="name"
          :sort-order="1"
          row-hover
          :row-class="() => 'clickable-row'"
          @row-click="open"
        >
          <template #empty>
            <EmptyState
              icon="pi-search"
              title="No matching instance"
              :description="`Nothing matches “${search.trim()}”.`"
            >
              <Button label="Clear the filter" severity="secondary" outlined @click="search = ''" />
            </EmptyState>
          </template>
          <Column field="name" header="Instance" sortable style="min-width: 220px">
            <template #body="{ data }">
              <div class="name-cell">
                <Avatar :label="initial(data.name)" class="entity-avatar" />
                <div class="lines">
                  <span class="primary">{{ data.name }}</span>
                  <span class="secondary">Database: {{ data.odoo_db }}</span>
                </div>
              </div>
            </template>
          </Column>
          <Column header="URL" header-class="hide-sm" body-class="hide-sm" style="min-width: 220px">
            <template #body="{ data }">
              <a
                :href="data.url"
                target="_blank"
                rel="noopener"
                class="link external"
                @click.stop
              >
                {{ data.url }}<span class="pi pi-external-link" aria-hidden="true" />
              </a>
            </template>
          </Column>
          <Column
            field="api_type"
            header="API type"
            sortable
            header-class="hide-sm"
            body-class="hide-sm"
            style="width: 130px"
          >
            <template #body="{ data }">
              <Tag :value="data.api_type" severity="secondary" />
            </template>
          </Column>
          <Column field="role" header="Role" sortable style="width: 110px">
            <template #body="{ data }">
              <Tag
                :value="data.role === 'admin' ? 'Admin' : 'Member'"
                :severity="data.role === 'admin' ? 'info' : 'secondary'"
              />
            </template>
          </Column>
          <Column header-class="col-actions" body-class="col-actions" style="width: 130px">
            <template #header><span class="sr-only">Actions</span></template>
            <template #body="{ data }">
              <div class="row-actions">
                <!-- Members cannot change an instance (API: 403). -->
                <Button
                  v-if="data.role === 'admin'"
                  v-tooltip.top="'Edit'"
                  icon="pi pi-pencil"
                  aria-label="Edit"
                  severity="secondary"
                  text
                  rounded
                  @click.stop="openEdit(data as Instance)"
                />
                <Button
                  v-if="data.role === 'admin'"
                  v-tooltip.top="'Delete'"
                  icon="pi pi-trash"
                  aria-label="Delete"
                  severity="danger"
                  text
                  rounded
                  @click.stop="remove(data as Instance)"
                />
                <span class="pi pi-angle-right chevron" aria-hidden="true" />
              </div>
            </template>
          </Column>
        </DataTable>
      </template>
    </section>

    <InstanceFormDialog v-model="dialogVisible" :instance="editing" @saved="onSaved" />
  </div>
</template>

<style scoped>
.row-actions {
  align-items: center;
}

.chevron {
  margin-left: 4px;
  color: var(--app-muted);
}
</style>
