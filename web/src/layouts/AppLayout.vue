<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import Button from 'primevue/button'
import Drawer from 'primevue/drawer'

import { useAuthStore } from '@/stores/auth'
import { useWorkspaceStore } from '@/stores/workspace'
import AppSidebar from './AppSidebar.vue'

const route = useRoute()

/** Mobile only: the sidebar opens in a drawer. */
const drawerOpen = ref(false)

// Loaded here, once for both sidebars (desktop aside and mobile drawer).
const auth = useAuthStore()
const workspace = useWorkspaceStore()
watch(
  () => auth.user?.id,
  (userId) => {
    workspace.reset()
    if (userId !== undefined) workspace.refresh()
  },
  { immediate: true },
)
</script>

<template>
  <div class="layout">
    <aside class="aside">
      <AppSidebar />
    </aside>

    <div class="content">
      <header class="mobile-bar">
        <Button
          icon="pi pi-bars"
          text
          severity="secondary"
          aria-label="Open the menu"
          @click="drawerOpen = true"
        />
        <span class="mobile-brand">apik-middleware</span>
      </header>

      <main :class="['main', { 'full-bleed': route.meta.fullBleed }]">
        <div class="container">
          <RouterView />
        </div>
      </main>
    </div>

    <Drawer v-model:visible="drawerOpen" class="mobile-drawer" :show-close-icon="false">
      <AppSidebar @navigate="drawerOpen = false" />
    </Drawer>
  </div>
</template>

<style scoped>
.layout {
  display: flex;
  height: 100%;
}

.aside {
  flex: 0 0 var(--app-sidebar-width);
  background-color: var(--app-panel);
  border-right: 1px solid var(--app-border);
}

.content {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.mobile-bar {
  display: none;
  align-items: center;
  gap: 8px;
  height: 56px;
  flex-shrink: 0;
  padding: 0 8px;
  background-color: var(--app-panel);
  border-bottom: 1px solid var(--app-border);
}

.mobile-brand {
  font-weight: 700;
}

.main {
  flex: 1;
  overflow: auto;
}

.container {
  padding: 32px 32px 48px;
}

/* Full-bleed pages (Docs): no padding, the page fills the content area. */
.full-bleed {
  display: flex;
  flex-direction: column;
}

.full-bleed .container {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 100%;
  padding: 0;
}

.full-bleed .container > * {
  flex: 1;
  min-height: 0;
}

@media (max-width: 900px) {
  .aside {
    display: none;
  }

  .mobile-bar {
    display: flex;
  }

  .container {
    padding: 20px 16px 32px;
  }

  .full-bleed .container {
    padding: 0;
  }
}
</style>

<style>
/* Drawer content is teleported to <body>: unscoped. */
.mobile-drawer.p-drawer {
  width: var(--app-sidebar-width);
}

.mobile-drawer .p-drawer-header {
  display: none;
}

.mobile-drawer .p-drawer-content {
  padding: 0;
}
</style>
