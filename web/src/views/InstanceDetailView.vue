<script setup lang="ts">
import { computed, provide, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Button from 'primevue/button'
import Tag from 'primevue/tag'

import EmptyState from '@/components/EmptyState.vue'
import InstanceFormDialog from '@/components/InstanceFormDialog.vue'
import LoadingOverlay from '@/components/LoadingOverlay.vue'
import PageHeader, { type Crumb } from '@/components/PageHeader.vue'
import { appsApi, instancesApi } from '@/api/instances'
import type { App, Instance } from '@/api/types'
import { useWorkspaceStore } from '@/stores/workspace'
import { notify } from '@/utils/feedback'
import { notifyError } from '@/utils/errors'
import { instanceContextKey } from './instance/context'

/**
 * Instance layout: header, vertical sub-navigation and one child route per section.
 * It fetches the instance once and shares it with the sections (provide/inject).
 */
const props = defineProps<{ instanceId: number }>()
const route = useRoute()
const router = useRouter()
const workspace = useWorkspaceStore()

const instance = ref<Instance | null>(null)
const apps = ref<App[]>([])
const loading = ref(false)
const instanceDialog = ref(false)

/** Members only see their own apps and cannot change the instance or its apps (API: 403). */
const isAdmin = computed(() => instance.value?.role === 'admin')

const navItems = computed(() => [
  { name: 'instance-apps', label: 'Apps', icon: 'pi-th-large', visible: true },
  { name: 'instance-models', label: 'Models', icon: 'pi-database', visible: true },
  { name: 'instance-access', label: 'Access', icon: 'pi-users', visible: isAdmin.value },
  { name: 'instance-settings', label: 'Settings', icon: 'pi-cog', visible: true },
])

const breadcrumb = computed<Crumb[]>(() => [
  { label: 'Instances', to: { name: 'instances' } },
  { label: instance.value?.name ?? '…' },
])

async function load() {
  loading.value = true
  instance.value = null
  try {
    const [loadedInstance, loadedApps] = await Promise.all([
      instancesApi.get(props.instanceId),
      appsApi.list(props.instanceId),
    ])
    instance.value = loadedInstance
    apps.value = loadedApps
  } catch (error) {
    notifyError(error)
  } finally {
    loading.value = false
  }
}

/** Refresh the instance only (sync status), keeping the apps list as is. */
async function reloadInstance() {
  try {
    instance.value = await instancesApi.get(props.instanceId)
  } catch (error) {
    notifyError(error)
  }
}

/** Refresh instance and apps without masking the page; losing access leaves the instance. */
async function reloadAll() {
  try {
    const [loadedInstance, loadedApps] = await Promise.all([
      instancesApi.get(props.instanceId),
      appsApi.list(props.instanceId),
    ])
    instance.value = loadedInstance
    apps.value = loadedApps
  } catch {
    await router.push({ name: 'instances' })
  }
}

function onInstanceSaved(saved: Instance) {
  instance.value = saved
  notify.success('Instance updated')
  workspace.refresh()
}

// Only valid once the instance is loaded: the sections are rendered under `v-if="instance"`.
provide(instanceContextKey, {
  instanceId: computed(() => props.instanceId),
  instance: computed({
    get: () => instance.value as Instance,
    set: (value) => (instance.value = value),
  }),
  apps,
  isAdmin,
  reloadInstance,
  reloadAll,
})

// The role is only known once the instance is loaded: a member on the Access section
// (deep link, or after removing their own admin right) is sent back to the apps.
watch(
  () => [instance.value, route.name] as const,
  ([loaded, name]) => {
    if (loaded && name === 'instance-access' && !isAdmin.value) {
      router.replace({ name: 'instance-apps', params: { instanceId: props.instanceId } })
    }
  },
)

watch(() => props.instanceId, load, { immediate: true })
</script>

<template>
  <LoadingOverlay :loading="loading">
    <template v-if="instance">
      <PageHeader :title="instance.name" :breadcrumb="breadcrumb">
        <template #meta>
          <Tag :value="instance.api_type" severity="secondary" />
          <Tag :value="isAdmin ? 'Admin' : 'Member'" :severity="isAdmin ? 'info' : 'secondary'" />
        </template>
        <template #subtitle>
          <a :href="instance.url" target="_blank" rel="noopener" class="link external">
            {{ instance.url }}<span class="pi pi-external-link" aria-hidden="true" />
          </a>
        </template>
        <template v-if="isAdmin" #actions>
          <Button
            icon="pi pi-pencil"
            label="Edit"
            severity="secondary"
            outlined
            @click="instanceDialog = true"
          />
        </template>
      </PageHeader>

      <div class="instance-body">
        <nav class="subnav" aria-label="Instance sections">
          <template v-for="item in navItems" :key="item.name">
            <RouterLink
              v-if="item.visible"
              :to="{ name: item.name, params: { instanceId } }"
              class="subnav-link"
              active-class="active"
            >
              <span class="pi" :class="item.icon" aria-hidden="true" />
              <span>{{ item.label }}</span>
              <span v-if="item.name === 'instance-apps'" class="count">{{ apps.length }}</span>
            </RouterLink>
          </template>
        </nav>

        <div class="instance-content">
          <RouterView v-if="route.name !== 'instance-access' || isAdmin" />
        </div>
      </div>

      <InstanceFormDialog v-model="instanceDialog" :instance="instance" @saved="onInstanceSaved" />
    </template>

    <section v-else-if="!loading" class="panel">
      <EmptyState
        icon="pi-exclamation-circle"
        title="Instance not found"
        description="It may have been deleted, or you no longer have access to it."
      >
        <Button
          icon="pi pi-arrow-left"
          label="Back to instances"
          severity="secondary"
          outlined
          @click="router.push({ name: 'instances' })"
        />
      </EmptyState>
    </section>
  </LoadingOverlay>
</template>

<style scoped>
.instance-body {
  display: flex;
  align-items: flex-start;
  gap: 24px;
}

.subnav {
  display: flex;
  flex: 0 0 200px;
  flex-direction: column;
  gap: 2px;
}

.subnav-link {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 10px;
  border-radius: 8px;
  color: var(--p-text-color);
  text-decoration: none;
  font-weight: 500;
  transition: background-color 0.15s;
}

.subnav-link .pi {
  color: var(--app-muted);
}

.subnav-link .count {
  margin-left: auto;
}

.subnav-link:hover {
  background-color: var(--app-subtle);
}

.subnav-link.active {
  color: var(--app-accent-text);
  background-color: var(--app-accent-soft);
}

.subnav-link.active .pi {
  color: inherit;
}

.instance-content {
  flex: 1;
  min-width: 0;
}

@media (max-width: 900px) {
  .instance-body {
    flex-direction: column;
    align-items: stretch;
    gap: 16px;
  }

  .subnav {
    flex: none;
    flex-direction: row;
    gap: 4px;
    overflow-x: auto;
  }

  .subnav-link {
    flex-shrink: 0;
    white-space: nowrap;
  }
}
</style>
