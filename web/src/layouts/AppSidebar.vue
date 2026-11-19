<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Avatar from 'primevue/avatar'
import IconField from 'primevue/iconfield'
import InputIcon from 'primevue/inputicon'
import InputText from 'primevue/inputtext'
import Menu from 'primevue/menu'
import type { MenuItem } from 'primevue/menuitem'
import Skeleton from 'primevue/skeleton'

import { useColorScheme } from '@/composables/useColorScheme'
import { useAuthStore } from '@/stores/auth'
import { useWorkspaceStore } from '@/stores/workspace'

/** Emitted after a navigation, so the mobile drawer can close. */
const emit = defineEmits<{ navigate: [] }>()

/** Above this many apps, the quick access gets a filter field. */
const FILTER_THRESHOLD = 6

const auth = useAuthStore()
const workspace = useWorkspaceStore()
const route = useRoute()
const router = useRouter()
const { scheme, toggle } = useColorScheme()

// The app pages have their own entry in the quick access.
const onInstancePage = computed(() => route.matched.some((record) => record.name === 'instance'))
const instancesActive = computed(() => route.name === 'instances' || onInstancePage.value)

const isCurrentApp = (instanceId: number, appId: number) =>
  route.name === 'app' &&
  Number(route.params.instanceId) === instanceId &&
  Number(route.params.appId) === appId

const isCurrentInstance = (instanceId: number) =>
  onInstancePage.value && Number(route.params.instanceId) === instanceId

const filter = ref('')

/** Instances that have apps, apps filtered by name (or by instance name). */
const visibleGroups = computed(() => {
  const term = filter.value.trim().toLowerCase()
  return workspace.groups
    .map((group) => ({
      ...group,
      apps:
        !term || group.instance.name.toLowerCase().includes(term)
          ? group.apps
          : group.apps.filter((app) => app.name.toLowerCase().includes(term)),
    }))
    .filter((group) => group.apps.length)
})

const initial = computed(() => auth.user?.username.charAt(0).toUpperCase() ?? '?')

const userMenu = ref<InstanceType<typeof Menu>>()
// Unique: the sidebar is rendered twice (desktop aside and mobile drawer).
const menuId = useId()
const appsTitleId = useId()
const userItems = computed<MenuItem[]>(() => [
  {
    label: 'Profile',
    icon: 'pi pi-user',
    command: () => {
      emit('navigate')
      router.push({ name: 'profile' })
    },
  },
  {
    label: scheme.value === 'dark' ? 'Light mode' : 'Dark mode',
    icon: scheme.value === 'dark' ? 'pi pi-sun' : 'pi pi-moon',
    command: toggle,
  },
  { separator: true },
  {
    label: 'Sign out',
    icon: 'pi pi-sign-out',
    command: async () => {
      emit('navigate')
      await auth.logout()
      await router.push({ name: 'login' })
    },
  },
])
</script>

<template>
  <div class="sidebar">
    <RouterLink :to="{ name: 'instances' }" class="brand" @click="emit('navigate')">
      <span class="logo" aria-hidden="true"><span class="pi pi-arrow-right-arrow-left" /></span>
      <span class="name">apik-middleware</span>
    </RouterLink>

    <nav class="nav" aria-label="Main">
      <RouterLink
        :to="{ name: 'instances' }"
        class="nav-link"
        :class="{ active: instancesActive }"
        :aria-current="instancesActive ? 'page' : undefined"
        @click="emit('navigate')"
      >
        <span class="pi pi-server" aria-hidden="true" />
        <span class="label">Instances</span>
        <span v-if="workspace.loaded" class="badge">{{ workspace.instanceCount }}</span>
      </RouterLink>
      <RouterLink
        :to="{ name: 'logs' }"
        class="nav-link"
        :class="{ active: route.name === 'logs' }"
        :aria-current="route.name === 'logs' ? 'page' : undefined"
        @click="emit('navigate')"
      >
        <span class="pi pi-list" aria-hidden="true" />
        <span class="label">Logs</span>
      </RouterLink>
    </nav>

    <section class="apps" :aria-labelledby="appsTitleId">
      <div class="section">
        <span :id="appsTitleId">Apps</span>
        <span v-if="workspace.loaded" class="badge">{{ workspace.appCount }}</span>
      </div>

      <IconField v-if="workspace.appCount > FILTER_THRESHOLD" class="filter">
        <InputIcon class="pi pi-search" />
        <InputText
          v-model="filter"
          type="search"
          size="small"
          placeholder="Find an app"
          aria-label="Find an app"
          fluid
        />
      </IconField>

      <div class="apps-list">
        <div v-if="!workspace.loaded" class="loading" aria-busy="true">
          <Skeleton v-for="n in 4" :key="n" height="1.6rem" class="skeleton" />
        </div>

        <p v-else-if="!workspace.appCount" class="hint">
          No app yet. Open an instance to create one.
        </p>

        <p v-else-if="!visibleGroups.length" class="hint">No app matches “{{ filter.trim() }}”.</p>

        <template v-else>
        <div v-for="group in visibleGroups" :key="group.instance.id" class="group">
          <RouterLink
            :to="{ name: 'instance', params: { instanceId: group.instance.id } }"
            class="group-title"
            :class="{ active: isCurrentInstance(group.instance.id) }"
            @click="emit('navigate')"
          >
            <span class="group-name">{{ group.instance.name }}</span>
            <span class="pi pi-angle-right" aria-hidden="true" />
          </RouterLink>
          <RouterLink
            v-for="app in group.apps"
            :key="app.id"
            :to="{ name: 'app', params: { instanceId: group.instance.id, appId: app.id } }"
            class="app-link"
            :class="{ active: isCurrentApp(group.instance.id, app.id) }"
            :aria-current="isCurrentApp(group.instance.id, app.id) ? 'page' : undefined"
            @click="emit('navigate')"
          >
            <span
              class="dot"
              :class="app.is_active ? 'on' : 'off'"
              :title="app.is_active ? 'Enabled' : 'Disabled'"
            />
            <span class="app-name">{{ app.name }}</span>
            <span v-if="!app.is_active" class="sr-only">(disabled)</span>
          </RouterLink>
        </div>
        </template>
      </div>
    </section>

    <nav class="nav nav-bottom" aria-label="Documentation">
      <RouterLink
        :to="{ name: 'api-docs' }"
        class="nav-link"
        :class="{ active: route.name === 'api-docs' }"
        :aria-current="route.name === 'api-docs' ? 'page' : undefined"
        @click="emit('navigate')"
      >
        <span class="pi pi-book" aria-hidden="true" />
        <span class="label">Docs</span>
      </RouterLink>
    </nav>

    <button
      type="button"
      class="account"
      aria-haspopup="true"
      :aria-controls="menuId"
      @click="userMenu?.toggle($event)"
    >
      <Avatar :label="initial" shape="circle" class="account-avatar" />
      <span class="who">
        <span class="username">{{ auth.user?.username }}</span>
        <span class="email">{{ auth.user?.email }}</span>
      </span>
      <span class="pi pi-ellipsis-v" aria-hidden="true" />
    </button>
    <Menu :id="menuId" ref="userMenu" :model="userItems" popup />
  </div>
</template>

<style scoped>
.sidebar {
  display: flex;
  flex-direction: column;
  height: 100%;
  padding: 16px 12px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 4px 8px 20px;
  color: var(--p-text-color);
  text-decoration: none;
}

.logo {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 9px;
  color: var(--p-primary-contrast-color);
  background: linear-gradient(135deg, var(--p-primary-400), var(--p-primary-700));
}

.logo .pi {
  font-size: 0.9rem;
}

.name {
  font-size: 1.05rem;
  font-weight: 700;
  letter-spacing: -0.01em;
}

.nav {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.nav-bottom {
  margin-top: 8px;
}

.nav-link {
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

.nav-link .pi {
  color: var(--app-muted);
}

.nav-link .label {
  flex: 1;
}

.nav-link:hover {
  background-color: var(--app-subtle);
}

.nav-link.active {
  color: var(--app-accent-text);
  background-color: var(--app-accent-soft);
}

.nav-link.active .pi {
  color: inherit;
}

.badge {
  min-width: 20px;
  padding: 0 6px;
  border-radius: 10px;
  font-size: 0.75rem;
  font-weight: 600;
  line-height: 20px;
  text-align: center;
  color: var(--app-muted);
  background-color: var(--app-subtle);
}

/* ------------------------------------------------------------ quick access */
.apps {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  margin-top: 20px;
}

.section {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 10px 8px;
  font-size: 0.72rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--app-muted);
}

.section .badge {
  text-transform: none;
  letter-spacing: 0;
}

.filter {
  margin: 0 2px 8px;
}

.apps-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  margin: 0 -4px;
  padding: 0 4px 12px;
}

.loading {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 4px 10px;
}

.hint {
  margin: 0;
  padding: 4px 10px;
  font-size: 0.85rem;
  color: var(--app-muted);
}

.group + .group {
  margin-top: 10px;
}

.group-title {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px 4px;
  border-radius: 6px;
  font-size: 0.8rem;
  font-weight: 600;
  color: var(--app-muted);
  text-decoration: none;
}

.group-title .pi {
  font-size: 0.65rem;
  opacity: 0;
  transition: opacity 0.15s;
}

.group-title:hover,
.group-title.active {
  color: var(--p-text-color);
}

.group-title:hover .pi {
  opacity: 1;
}

.group-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.app-link {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 7px 10px 7px 14px;
  border-radius: 8px;
  color: var(--p-text-color);
  text-decoration: none;
  transition: background-color 0.15s;
}

.app-link:hover {
  background-color: var(--app-subtle);
}

.app-link.active {
  color: var(--app-accent-text);
  background-color: var(--app-accent-soft);
  font-weight: 500;
}

.app-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.dot {
  flex-shrink: 0;
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.dot.on {
  background-color: var(--p-green-500);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--p-green-500) 20%, transparent);
}

.dot.off {
  background-color: var(--p-surface-400);
}

/* ---------------------------------------------------------------- account */
.account {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  margin-top: 8px;
  padding: 10px;
  border: 1px solid var(--app-border);
  border-radius: 10px;
  background: var(--app-panel);
  font: inherit;
  text-align: left;
  color: var(--p-text-color);
  cursor: pointer;
}

.account:hover {
  background-color: var(--app-subtle);
}

.account-avatar.p-avatar {
  flex-shrink: 0;
  font-weight: 600;
  color: var(--p-primary-contrast-color);
  background-color: var(--p-primary-color);
}

.who {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
}

.username {
  font-weight: 600;
}

.email {
  overflow: hidden;
  font-size: 0.8rem;
  color: var(--app-muted);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.account > .pi {
  color: var(--app-muted);
}
</style>
