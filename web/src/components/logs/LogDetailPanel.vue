<script setup lang="ts">
/**
 * Detail of one recorded call, docked next to the table (or in its place on a
 * narrow page). Loaded with GET /logs/{id}: the list rows carry no bodies.
 * Bodies only come back for admins of the entry's instance, when kept.
 */
import { computed, ref, watch } from 'vue'
import Button from 'primevue/button'
import ProgressSpinner from 'primevue/progressspinner'
import Tag from 'primevue/tag'

import JsonTree from '@/components/JsonTree.vue'
import { ApiError } from '@/api/client'
import { logsApi } from '@/api/instances'
import type { CallLog, CallLogDetail } from '@/api/types'
import { useWorkspaceStore } from '@/stores/workspace'
import { durationLabel, statusSeverity } from '@/utils/callLog'
import { notifyError } from '@/utils/errors'
import { notify } from '@/utils/feedback'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  logId: number
  /** The entry's row when it is among the loaded rows: the header shows while loading. */
  row: CallLog | null
  hasPrevious: boolean
  hasNext: boolean
  /** Narrow page: the panel replaces the table, with a back arrow. */
  narrow: boolean
}>()

const emit = defineEmits<{ previous: []; next: []; close: [] }>()

const panel = ref<HTMLElement | null>(null)
const heading = ref<HTMLElement | null>(null)

defineExpose({
  /** Bring the panel's top (header and navigation) into view. */
  reveal: () => panel.value?.scrollIntoView({ block: 'start' }),
  /** Move the focus to the heading (narrow page: the focused row was hidden). */
  focusHeading: () => heading.value?.focus({ preventScroll: true }),
})

const workspace = useWorkspaceStore()

const detail = ref<CallLogDetail | null>(null)
const loading = ref(false)
const notFound = ref(false)
const failure = ref<string | null>(null)

// Request-order guard: only the latest load may update the panel.
let seq = 0

async function load(id: number) {
  const current = ++seq
  detail.value = null
  notFound.value = false
  failure.value = null
  loading.value = true
  try {
    const loaded = await logsApi.get(id)
    if (current === seq) detail.value = loaded
  } catch (error) {
    if (current !== seq) return
    if (error instanceof ApiError && error.status === 404) {
      notFound.value = true
    } else {
      notifyError(error)
      failure.value = error instanceof Error ? error.message : 'Unexpected error'
    }
  } finally {
    if (current === seq) loading.value = false
  }
}

watch(() => props.logId, load, { immediate: true })

/** Header data: the loaded detail, else the list row. */
const head = computed<CallLog | null>(() => detail.value ?? props.row)

const instanceGroup = computed(() =>
  detail.value ? workspace.groups.find((g) => g.instance.id === detail.value?.instance_id) : undefined,
)
const role = computed(() => instanceGroup.value?.instance.role ?? null)

/** A deleted app (rows kept for admins) has no page to link to. */
const appLinked = computed(() => {
  if (!detail.value) return false
  if (!workspace.loaded) return true
  return instanceGroup.value?.apps.some((a) => a.id === detail.value?.app_id) ?? false
})

const hasError = computed(() => !!(detail.value?.error_name || detail.value?.error_message))
const hasBody = computed(
  () => detail.value !== null && (detail.value.request_body !== null || detail.value.response_body !== null),
)

async function copy(text: string, what: string) {
  if (!navigator.clipboard?.writeText) {
    notify.error('Could not copy to the clipboard')
    return
  }
  try {
    await navigator.clipboard.writeText(text)
    notify.success(`${what} copied`)
  } catch {
    notify.error('Could not copy to the clipboard')
  }
}
</script>

<template>
  <section ref="panel" class="log-detail" aria-label="Log entry">
    <header class="detail-head">
      <Button
        v-if="narrow"
        icon="pi pi-arrow-left"
        severity="secondary"
        text
        rounded
        aria-label="Back to the list"
        @click="emit('close')"
      />
      <div class="title">
        <h2 v-if="head" ref="heading" tabindex="-1" class="mono">{{ head.model }} / {{ head.method }}</h2>
        <h2 v-else ref="heading" tabindex="-1">Log entry</h2>
        <template v-if="head">
          <Tag :value="String(head.status)" :severity="statusSeverity(head.status)" />
          <span class="muted">{{ durationLabel(head) }}</span>
        </template>
      </div>
      <div class="nav">
        <Button
          icon="pi pi-chevron-up"
          severity="secondary"
          text
          rounded
          :disabled="!hasPrevious"
          aria-label="Previous entry"
          title="Previous (↑ or k)"
          @click="emit('previous')"
        />
        <Button
          icon="pi pi-chevron-down"
          severity="secondary"
          text
          rounded
          :disabled="!hasNext"
          aria-label="Next entry"
          title="Next (↓ or j)"
          @click="emit('next')"
        />
        <Button
          v-if="!narrow"
          icon="pi pi-times"
          severity="secondary"
          text
          rounded
          aria-label="Close"
          title="Close (Esc)"
          @click="emit('close')"
        />
      </div>
    </header>

    <div class="detail-body">
      <div v-if="loading" class="center"><ProgressSpinner style="width: 32px; height: 32px" /></div>

      <p v-else-if="notFound" class="message">This log entry does not exist or is not visible to you.</p>

      <div v-else-if="failure" class="message">
        <p>{{ failure }}</p>
        <Button label="Retry" severity="secondary" outlined size="small" @click="load(logId)" />
      </div>

      <template v-else-if="detail">
        <section class="block">
          <h3>Summary</h3>
          <dl class="properties">
            <div>
              <dt>Time</dt>
              <dd>{{ formatDateTime(detail.created_at) }}</dd>
            </div>
            <div>
              <dt>Instance</dt>
              <dd>
                <RouterLink :to="{ name: 'instance', params: { instanceId: detail.instance_id } }" class="link">
                  {{ detail.instance_name }}
                </RouterLink>
              </dd>
            </div>
            <div>
              <dt>App</dt>
              <dd>
                <RouterLink
                  v-if="appLinked"
                  :to="{ name: 'app', params: { instanceId: detail.instance_id, appId: detail.app_id } }"
                  class="link"
                >
                  {{ detail.app_name }}
                </RouterLink>
                <span v-else>{{ detail.app_name }}</span>
              </dd>
            </div>
            <div>
              <dt>Key</dt>
              <dd class="mono">{{ detail.key_prefix }}</dd>
            </div>
            <div>
              <dt>Records (ids)</dt>
              <dd>{{ detail.ids_count ?? '—' }}</dd>
            </div>
            <div>
              <dt>Parameters</dt>
              <dd class="mono">{{ detail.param_names?.length ? detail.param_names.join(', ') : '—' }}</dd>
            </div>
            <div>
              <dt>Request size</dt>
              <dd>{{ detail.request_bytes }} bytes</dd>
            </div>
            <div>
              <dt>Response size</dt>
              <dd>{{ detail.response_bytes }} bytes</dd>
            </div>
          </dl>
        </section>

        <section v-if="hasError" class="block">
          <h3>Error</h3>
          <p v-if="detail.error_name" class="mono error-name">{{ detail.error_name }}</p>
          <p v-if="detail.error_message" class="error-message">{{ detail.error_message }}</p>
        </section>

        <section v-if="detail.request_body !== null" class="block">
          <div class="body-head">
            <h3>
              Request body
              <span v-if="detail.request_truncated" class="muted">(truncated at 1 MB)</span>
            </h3>
            <Button
              icon="pi pi-copy"
              severity="secondary"
              text
              rounded
              aria-label="Copy request body"
              @click="copy(detail.request_body ?? '', 'Request body')"
            />
          </div>
          <JsonTree :key="`request-${detail.id}`" :value="detail.request_body" />
        </section>

        <section v-if="detail.response_body !== null" class="block">
          <div class="body-head">
            <h3>
              Response body
              <span v-if="detail.response_truncated" class="muted">(truncated at 1 MB)</span>
            </h3>
            <Button
              icon="pi pi-copy"
              severity="secondary"
              text
              rounded
              aria-label="Copy response body"
              @click="copy(detail.response_body ?? '', 'Response body')"
            />
          </div>
          <JsonTree :key="`response-${detail.id}`" :value="detail.response_body" />
        </section>

        <p v-if="role === 'member' && detail.has_payload" class="note">
          <span class="pi pi-info-circle" aria-hidden="true" />
          Bodies are visible to instance admins only.
        </p>
        <p v-else-if="role === 'admin' && !hasBody" class="note">
          <span class="pi pi-info-circle" aria-hidden="true" />
          Bodies are kept only while the app's debug mode is on.
        </p>
      </template>
    </div>
  </section>
</template>

<style scoped>
.log-detail {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  min-width: 0;
}

.detail-head {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px 8px 20px;
  border-bottom: 1px solid var(--app-border);
}

.title {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
}

.title h2 {
  outline: none;
  font-size: 1rem;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.nav {
  flex-shrink: 0;
  display: flex;
  align-items: center;
}

.detail-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 16px 20px 24px;
}

.center {
  display: flex;
  justify-content: center;
  padding: 32px;
}

.message {
  margin: 16px 0;
  color: var(--app-muted);
}

.message p {
  margin: 0 0 12px;
}

.block + .block {
  margin-top: 24px;
}

.block h3 {
  margin-bottom: 10px;
  font-size: 0.95rem;
  font-weight: 600;
}

.block h3 .muted {
  font-weight: 400;
}

.properties {
  border: 1px solid var(--app-border);
}

.error-name {
  margin: 0 0 6px;
  font-weight: 600;
  color: var(--p-red-600);
  overflow-wrap: anywhere;
}

.app-dark .error-name {
  color: var(--p-red-400);
}

.error-message {
  margin: 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.body-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
}

.body-head h3 {
  margin-bottom: 0;
}

.note {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin: 24px 0 0;
  color: var(--app-muted);
}
</style>
