<script setup lang="ts">
/**
 * Read-only table: each user with the apps of the instance they are a member of.
 * Built from the per-app members routes; membership is managed on each app's page.
 */
import { ref, watch } from 'vue'
import Button from 'primevue/button'
import Column from 'primevue/column'
import DataTable from 'primevue/datatable'

import { appsApi, membersApi } from '@/api/instances'
import type { App, Member } from '@/api/types'
import EmptyState from '@/components/EmptyState.vue'
import { notifyError } from '@/utils/errors'

const props = defineProps<{ instanceId: number }>()

interface AccessRow {
  id: number
  username: string
  email: string
  apps: { id: number; name: string }[]
}

const rows = ref<AccessRow[]>([])
const loading = ref(false)
const partial = ref(false)
let token = 0

const byText = (a: string, b: string) => a.localeCompare(b)

async function load() {
  const current = ++token
  const instanceId = props.instanceId
  loading.value = true
  partial.value = false
  const byUser = new Map<number, AccessRow>()
  let failed = false
  const firstError: unknown[] = []
  try {
    let apps: App[]
    try {
      apps = await appsApi.list(instanceId)
    } catch (error) {
      failed = true
      firstError.push(error)
      apps = []
    }
    const results = await Promise.allSettled(
      apps.map((app) => membersApi.listAppMembers(instanceId, app.id)),
    )
    results.forEach((result, index) => {
      if (result.status === 'rejected') {
        failed = true
        firstError.push(result.reason)
        return
      }
      const app = apps[index]
      if (!app) return
      result.value.forEach((member: Member) => {
        const row = byUser.get(member.id) ?? {
          id: member.id,
          username: member.username,
          email: member.email,
          apps: [],
        }
        row.apps.push({ id: app.id, name: app.name })
        byUser.set(member.id, row)
      })
    })
    if (current !== token) return
    const list = [...byUser.values()]
    list.forEach((row) => row.apps.sort((a, b) => byText(a.name, b.name)))
    list.sort((a, b) => byText(a.username, b.username))
    rows.value = list
    partial.value = failed
    if (failed) notifyError(firstError[0])
  } finally {
    if (current === token) loading.value = false
  }
}

// Loaded once on mount (and if the instance changes); the Refresh button reloads on demand.
watch(() => props.instanceId, load, { immediate: true })
</script>

<template>
  <section class="panel">
    <div class="panel-header">
      <h2>App members <span class="count">{{ rows.length }}</span></h2>
      <Button
        icon="pi pi-refresh"
        text
        severity="secondary"
        aria-label="Refresh app members"
        :loading="loading"
        @click="load"
      />
    </div>

    <p v-if="partial" class="panel-body partial" role="status">Some apps could not be loaded</p>

    <EmptyState
      v-if="!loading && !rows.length && !partial"
      icon="pi-users"
      title="No app member yet. Add members from each app's page."
    />

    <DataTable v-else-if="rows.length || loading" :value="rows" data-key="id" :loading="loading">
      <Column field="username" header="User" style="min-width: 180px">
        <template #body="{ data }">
          <div class="user-cell">
            <span class="primary">{{ data.username }}</span>
            <span class="muted">{{ data.email }}</span>
          </div>
        </template>
      </Column>
      <Column header="Apps">
        <template #body="{ data }">
          <span class="apps">
            <RouterLink
              v-for="app in (data as AccessRow).apps"
              :key="app.id"
              :to="{ name: 'app', params: { instanceId, appId: app.id } }"
              class="app-link"
            >
              {{ app.name }}
            </RouterLink>
          </span>
        </template>
      </Column>
    </DataTable>
  </section>
</template>

<style scoped>
.partial {
  padding-bottom: 0;
  color: var(--p-red-500);
}

.user-cell .primary {
  font-weight: 600;
}

.user-cell {
  display: flex;
  flex-direction: column;
}

.apps {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
}

.app-link {
  color: var(--p-primary-color);
  text-decoration: none;
}

.app-link:hover {
  text-decoration: underline;
}
</style>
