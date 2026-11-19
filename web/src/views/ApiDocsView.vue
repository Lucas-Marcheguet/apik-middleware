<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, shallowRef, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ApiReference } from '@scalar/api-reference'
import '@scalar/api-reference/style.css'

import { API_SERVER_URL } from '@/api/client'
import { docsApi } from '@/api/instances'
import EmptyState from '@/components/EmptyState.vue'
import LoadingOverlay from '@/components/LoadingOverlay.vue'
import { useColorScheme } from '@/composables/useColorScheme'
import { notifyError } from '@/utils/errors'

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

const route = useRoute()
const { scheme } = useColorScheme()

interface Parameter {
  name?: string
  in?: string
  example?: unknown
  schema?: Record<string, unknown>
}
type PathItem = { parameters?: Parameter[] } & Record<string, unknown>
interface OpenApiDoc {
  servers?: { url: string }[]
  paths?: Record<string, PathItem>
  [key: string]: unknown
}

// Shallow: the document is never mutated, and structuredClone cannot clone a reactive proxy.
const doc = shallowRef<OpenApiDoc | null>(null)
const loading = ref(false)
const failed = ref(false)

/** `?app=<uuid>`, when it is a UUID. */
const appUuid = computed(() => {
  const value = route.query.app
  const raw = Array.isArray(value) ? value[0] : value
  return raw && UUID_RE.test(raw) ? raw : null
})

/** Every parameter list of a path item: shared ones and those of each operation. */
function parameterLists(item: PathItem) {
  const lists: Parameter[][] = []
  if (item.parameters) lists.push(item.parameters)
  for (const operation of Object.values(item)) {
    const params = (operation as { parameters?: unknown } | null)?.parameters
    if (operation !== item.parameters && Array.isArray(params)) lists.push(params as Parameter[])
  }
  return lists
}

/** Deep copy of the document with the servers, and the app UUID as the parameter example. */
const content = computed(() => {
  if (!doc.value) return null
  const copy = structuredClone(doc.value)
  copy.servers = [{ url: API_SERVER_URL }]
  const uuid = appUuid.value
  if (uuid) {
    for (const item of Object.values(copy.paths ?? {})) {
      for (const list of parameterLists(item)) {
        for (const param of list) {
          if (param.name === 'app_uuid' && param.in === 'path') {
            param.example = uuid
            param.schema = { ...param.schema, default: uuid }
          }
        }
      }
    }
  }
  return copy
})

const configuration = computed(() => ({
  content: content.value ?? undefined,
  hideClientButton: true,
  hideDarkModeToggle: true,
  forceDarkModeState: scheme.value,
  withDefaultFonts: false,
  // Private document: nothing may reach Scalar's cloud. proxyUrl is left unset (no request proxy).
  showDeveloperTools: 'never' as const,
  agent: { disabled: true },
  mcp: { disabled: true },
  telemetry: false,
}))

// Scalar toggles these classes on <body> and never removes them: do not leak them to the app.
onBeforeUnmount(() => {
  document.body.classList.remove('dark-mode', 'light-mode')
})

onMounted(async () => {
  loading.value = true
  try {
    doc.value = (await docsApi.json2Reference()) as OpenApiDoc
  } catch (error) {
    failed.value = true
    notifyError(error)
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <LoadingOverlay :loading="loading" class="docs-overlay">
    <div class="api-docs">
      <ApiReference v-if="content" :configuration="configuration" />
      <EmptyState
        v-else-if="failed"
        icon="pi-exclamation-circle"
        title="API reference unavailable"
        description="The documentation could not be loaded. Reload the page to try again."
      />
    </div>
  </LoadingOverlay>
</template>

<style scoped>
.docs-overlay {
  display: flex;
  flex-direction: column;
}

.api-docs {
  flex: 1;
  min-height: 0;
}
</style>

<!-- Scalar renders under .api-docs; its variables are re-pointed at the app tokens. -->
<style>
/* Scalar's mode class sits on <body>, an ancestor of .api-docs: target the .scalar-app root,
   with enough specificity to win in both modes. */
body .api-docs .scalar-app,
body.light-mode .api-docs .scalar-app,
body.dark-mode .api-docs .scalar-app {
  --scalar-font: Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  --scalar-font-code: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  --scalar-color-1: var(--p-text-color);
  --scalar-color-2: var(--p-text-muted-color);
  --scalar-color-3: var(--app-muted);
  --scalar-color-accent: var(--p-primary-color);
  --scalar-background-1: var(--app-bg);
  --scalar-background-2: var(--app-panel);
  --scalar-background-3: var(--app-subtle);
  --scalar-background-accent: var(--app-accent-soft);
  --scalar-border-color: var(--app-border);
  --scalar-sidebar-background-1: var(--app-panel);
  --scalar-sidebar-color-1: var(--p-text-color);
  --scalar-sidebar-color-2: var(--app-muted);
  --scalar-sidebar-border-color: var(--app-border);
  --scalar-sidebar-item-hover-background: var(--app-subtle);
  --scalar-sidebar-item-active-background: var(--app-accent-soft);
  --scalar-sidebar-color-active: var(--app-accent-text);
  --scalar-link-color: var(--p-primary-color);
}
</style>
