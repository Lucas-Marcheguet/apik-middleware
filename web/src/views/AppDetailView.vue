<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import Button from 'primevue/button'
import Column from 'primevue/column'
import DataTable from 'primevue/datatable'
import Message from 'primevue/message'
import SelectButton from 'primevue/selectbutton'
import Tag from 'primevue/tag'
import ToggleSwitch from 'primevue/toggleswitch'
import vTooltip from 'primevue/tooltip'

import ApiKeyCreateDialog from '@/components/ApiKeyCreateDialog.vue'
import EmptyState from '@/components/EmptyState.vue'
import LoadingOverlay from '@/components/LoadingOverlay.vue'
import KeyRightsDialog from '@/components/KeyRightsDialog.vue'
import MembersPanel from '@/components/MembersPanel.vue'
import PageHeader, { type Crumb } from '@/components/PageHeader.vue'
import { API_SERVER_URL } from '@/api/client'
import { apiKeysApi, appsApi, instancesApi, membersApi } from '@/api/instances'
import type { ApiKey, ApiKeyCreated, App, Instance } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { useWorkspaceStore } from '@/stores/workspace'
import { notifyError } from '@/utils/errors'
import { confirmAction, notify } from '@/utils/feedback'
import { formatDateTime } from '@/utils/format'

const PAGE_SIZE = 10

const props = defineProps<{ instanceId: number; appId: number }>()
const router = useRouter()
const auth = useAuthStore()
const workspace = useWorkspaceStore()

const instance = ref<Instance | null>(null)
const app = ref<App | null>(null)
const keys = ref<ApiKey[]>([])
const loading = ref(false)
const togglingActive = ref(false)
const togglingDebug = ref(false)
const createDialog = ref(false)
const rightsDialog = ref(false)
const rightsKey = ref<ApiKey | null>(null)

function openRights(key: ApiKey) {
  rightsKey.value = key
  rightsDialog.value = true
}

type KeyStatus = 'active' | 'expired' | 'revoked'
type KeyFilter = KeyStatus | 'all'

const STATUS_TAG: Record<KeyStatus, { label: string; severity: 'success' | 'secondary' | 'danger' }> =
  {
    active: { label: 'Active', severity: 'success' },
    expired: { label: 'Expired', severity: 'secondary' },
    revoked: { label: 'Revoked', severity: 'danger' },
  }

function keyStatus(key: ApiKey): KeyStatus {
  if (key.revoked_at) return 'revoked'
  if (key.expires_at && new Date(key.expires_at).getTime() <= Date.now()) return 'expired'
  return 'active'
}

const filter = ref<KeyFilter>('all')

const counts = computed(() => {
  const result: Record<KeyFilter, number> = { all: keys.value.length, active: 0, expired: 0, revoked: 0 }
  for (const key of keys.value) result[keyStatus(key)] += 1
  return result
})

const filterOptions = computed(() =>
  (['all', 'active', 'expired', 'revoked'] as const).map((value) => ({
    value,
    label: `${value === 'all' ? 'All' : STATUS_TAG[value].label} (${counts.value[value]})`,
  })),
)

const visibleKeys = computed(() =>
  filter.value === 'all' ? keys.value : keys.value.filter((k) => keyStatus(k) === filter.value),
)

/** Members manage the app's keys; enabling the app and its members are admin-only (API: 403). */
const isAdmin = computed(() => instance.value?.role === 'admin')

/** Rebuilt only when the app changes: MembersPanel reloads when `load` changes. */
const memberCalls = computed(() => {
  const { instanceId, appId } = props
  return {
    load: () => membersApi.listAppMembers(instanceId, appId),
    add: (user: string) => membersApi.addAppMember(instanceId, appId, user),
    remove: (userId: number) => membersApi.removeAppMember(instanceId, appId, userId),
  }
})

const breadcrumb = computed<Crumb[]>(() => [
  { label: 'Instances', to: { name: 'instances' } },
  {
    label: instance.value?.name ?? '…',
    to: { name: 'instance', params: { instanceId: props.instanceId } },
  },
  { label: app.value?.name ?? '…' },
])

const newestFirst = (list: ApiKey[]) =>
  list.sort((a, b) => b.created_at.localeCompare(a.created_at))

async function load() {
  loading.value = true
  try {
    const [loadedInstance, loadedApp, loadedKeys] = await Promise.all([
      instancesApi.get(props.instanceId),
      appsApi.get(props.instanceId, props.appId),
      apiKeysApi.list(props.instanceId, props.appId),
    ])
    instance.value = loadedInstance
    app.value = loadedApp
    keys.value = newestFirst(loadedKeys)
  } catch (error) {
    notifyError(error)
  } finally {
    loading.value = false
  }
}

async function toggleActive(value: boolean) {
  if (!app.value) return
  togglingActive.value = true
  try {
    app.value = await appsApi.update(props.instanceId, props.appId, { is_active: value })
    notify.success(value ? 'App enabled' : 'App disabled')
    workspace.refresh()
  } catch (error) {
    notifyError(error)
  } finally {
    togglingActive.value = false
  }
}

const DEBUG_HELP =
  'While debug is on, the request and response bodies of this app are kept for 7 days and visible to instance admins only.'

/** Debug is on while the window end is in the future. */
const debugOn = computed(
  () => !!app.value?.debug_until && new Date(app.value.debug_until).getTime() > Date.now(),
)

async function toggleDebug(value: boolean) {
  if (!app.value) return
  if (value) {
    const confirmed = await confirmAction({
      header: 'Enable debug',
      message: DEBUG_HELP,
      acceptLabel: 'Enable',
    })
    if (!confirmed) return
  }
  togglingDebug.value = true
  try {
    app.value = await appsApi.setDebug(props.instanceId, props.appId, value)
    notify.success(value ? 'Debug enabled' : 'Debug disabled')
  } catch (error) {
    notifyError(error)
  } finally {
    togglingDebug.value = false
  }
}

/** Base URL of the app's endpoint: append `{model}/{method}`. */
const baseUrl = computed(() =>
  app.value ? `${API_SERVER_URL}/app/${app.value.uuid}/json/2/` : '',
)

async function copyBaseUrl() {
  // navigator.clipboard is undefined outside secure contexts (plain http other than localhost).
  try {
    if (!navigator.clipboard?.writeText) throw new Error('Clipboard unavailable')
    await navigator.clipboard.writeText(baseUrl.value)
    notify.success('Base URL copied')
  } catch {
    notify.error('Could not copy to the clipboard')
  }
}

function openApiDocs() {
  if (!app.value) return
  router.push({ name: 'api-docs', query: { app: app.value.uuid } })
}

function openLogs() {
  router.push({
    name: 'logs',
    query: { instance: String(props.instanceId), app: String(props.appId) },
  })
}

function onKeyCreated(created: ApiKeyCreated) {
  // Keep the listing free of the raw secret.
  const { id, app_id, prefix, created_at, expires_at, revoked_at } = created
  keys.value.unshift({ id, app_id, prefix, created_at, expires_at, revoked_at })
  filter.value = 'all'
}

async function revoke(key: ApiKey) {
  const confirmed = await confirmAction({
    header: 'Revoke API key',
    message: `Revoke the key "${key.prefix}…"? Apps using it will be rejected immediately. This cannot be undone.`,
    acceptLabel: 'Revoke',
  })
  if (!confirmed) return
  try {
    await apiKeysApi.revoke(props.instanceId, props.appId, key.id)
    // The API answers 204 without the key: reload to get the exact revoked_at.
    keys.value = newestFirst(await apiKeysApi.list(props.instanceId, props.appId))
    notify.success('API key revoked')
  } catch (error) {
    notifyError(error)
  }
}

watch(() => [props.instanceId, props.appId], load, { immediate: true })
</script>

<template>
  <LoadingOverlay :loading="loading">
    <template v-if="app">
      <PageHeader :title="app.name" :breadcrumb="breadcrumb">
        <template #meta>
          <Tag
            :value="app.is_active ? 'Enabled' : 'Disabled'"
            :severity="app.is_active ? 'success' : 'secondary'"
          />
        </template>
        <template #subtitle>
          App of
          <RouterLink :to="{ name: 'instance', params: { instanceId } }" class="link">
            {{ instance?.name }}
          </RouterLink>
        </template>
        <template #actions>
          <label class="enable" for="app-active-toggle">
            <ToggleSwitch
              :model-value="app.is_active"
              input-id="app-active-toggle"
              :disabled="!isAdmin || togglingActive"
              @update:model-value="toggleActive"
            />
            Enabled
          </label>
          <label v-if="isAdmin" class="enable" for="app-debug-toggle">
            <ToggleSwitch
              :model-value="debugOn"
              input-id="app-debug-toggle"
              :disabled="togglingDebug"
              aria-describedby="app-debug-help"
              @update:model-value="toggleDebug"
            />
            Debug
          </label>
          <Button
            icon="pi pi-list"
            label="Logs"
            severity="secondary"
            outlined
            @click="openLogs"
          />
          <Button icon="pi pi-plus" label="New API key" @click="createDialog = true" />
        </template>
      </PageHeader>

      <Message v-if="isAdmin && debugOn" severity="info" icon="pi pi-bug" class="notice">
        Debug until {{ formatDateTime(app.debug_until) }}.
        <span id="app-debug-help">{{ DEBUG_HELP }}</span>
      </Message>
      <p v-else-if="isAdmin" id="app-debug-help" class="muted debug-help">{{ DEBUG_HELP }}</p>

      <Message v-if="!app.is_active" severity="warn" icon="pi pi-ban" class="notice">
        This app is disabled: requests made with its API keys are rejected (403).
      </Message>

      <section class="panel base-url">
        <span class="base-url-label">Base URL</span>
        <code class="mono base-url-value">{{ baseUrl }}</code>
        <Button
          v-tooltip.top="'Copy'"
          icon="pi pi-copy"
          aria-label="Copy the base URL"
          severity="secondary"
          text
          size="small"
          @click="copyBaseUrl"
        />
        <Button
          icon="pi pi-book"
          label="API docs"
          severity="secondary"
          outlined
          size="small"
          @click="openApiDocs"
        />
      </section>

      <section class="panel">
        <div class="panel-header">
          <h2>API keys <span class="count">{{ counts.active }} active</span></h2>
          <SelectButton
            v-if="keys.length"
            v-model="filter"
            :options="filterOptions"
            option-label="label"
            option-value="value"
            :allow-empty="false"
            size="small"
            aria-label="Filter keys by status"
          />
        </div>

        <EmptyState
          v-if="!keys.length"
          icon="pi-key"
          title="No API key yet"
          description="Generate a key and send it in the X-API-Key header of the app's requests."
        >
          <Button icon="pi pi-plus" label="New API key" @click="createDialog = true" />
        </EmptyState>

        <DataTable
          v-else
          :value="visibleKeys"
          data-key="id"
          :paginator="visibleKeys.length > PAGE_SIZE"
          :rows="PAGE_SIZE"
        >
          <template #empty>
            <EmptyState icon="pi-filter" title="No key with this status" />
          </template>
          <Column header="Key" style="min-width: 150px">
            <template #body="{ data }">
              <span class="key">
                <span class="pi pi-key" aria-hidden="true" />
                <span class="mono">{{ data.prefix }}…</span>
              </span>
            </template>
          </Column>
          <Column header="Status" style="min-width: 190px">
            <template #body="{ data }">
              <div class="status">
                <Tag
                  :value="STATUS_TAG[keyStatus(data as ApiKey)].label"
                  :severity="STATUS_TAG[keyStatus(data as ApiKey)].severity"
                />
                <span v-if="data.revoked_at" class="muted hide-sm">
                  {{ formatDateTime(data.revoked_at) }}
                </span>
              </div>
            </template>
          </Column>
          <Column header="Created" header-class="hide-sm" body-class="hide-sm" style="min-width: 160px">
            <template #body="{ data }">{{ formatDateTime(data.created_at) }}</template>
          </Column>
          <Column header="Expires" style="min-width: 160px">
            <template #body="{ data }">
              <span :class="{ muted: !data.expires_at }">
                {{ formatDateTime(data.expires_at, 'Never') }}
              </span>
            </template>
          </Column>
          <Column header-class="col-actions" body-class="col-actions" style="width: 210px">
            <template #header><span class="sr-only">Actions</span></template>
            <template #body="{ data }">
              <Button
                v-tooltip.top="'Rights'"
                icon="pi pi-shield"
                label="Rights"
                aria-label="Rights"
                class="label-hide-sm"
                severity="secondary"
                text
                size="small"
                @click="openRights(data as ApiKey)"
              />
              <Button
                v-if="!data.revoked_at"
                icon="pi pi-ban"
                label="Revoke"
                aria-label="Revoke"
                class="label-hide-sm"
                severity="danger"
                text
                size="small"
                @click="revoke(data as ApiKey)"
              />
            </template>
          </Column>
        </DataTable>
      </section>

      <MembersPanel
        v-if="isAdmin && auth.user"
        title="App members"
        empty-text="No member yet: only the instance admins can see this app."
        :load="memberCalls.load"
        :add="memberCalls.add"
        :remove="memberCalls.remove"
        :current-user-id="auth.user.id"
      />

      <ApiKeyCreateDialog
        v-model="createDialog"
        :instance-id="instanceId"
        :app-id="appId"
        :keys="keys"
        @created="onKeyCreated"
      />
      <KeyRightsDialog
        v-if="rightsKey"
        v-model="rightsDialog"
        :instance-id="instanceId"
        :app-id="appId"
        :api-key="rightsKey"
      />
    </template>

    <section v-else-if="!loading" class="panel">
      <EmptyState
        icon="pi-exclamation-circle"
        title="App not found"
        description="It may have been deleted, or you no longer have access to it."
      >
        <Button
          icon="pi pi-arrow-left"
          label="Back to the instance"
          severity="secondary"
          outlined
          @click="router.push({ name: 'instance', params: { instanceId } })"
        />
      </EmptyState>
    </section>
  </LoadingOverlay>
</template>

<style scoped>
.enable {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin-right: 8px;
  font-weight: 500;
  cursor: pointer;
}

.debug-help {
  margin: 0 0 20px;
  font-size: 0.875rem;
}

.notice {
  margin-bottom: 20px;
}

.base-url {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  margin-bottom: 20px;
  padding: 12px 16px;
}

.base-url-label {
  font-weight: 600;
}

.base-url-value {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
  font-size: 0.85rem;
}

.key {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.key .pi {
  color: var(--app-muted);
}

.status {
  display: flex;
  align-items: center;
  gap: 8px;
}
</style>
