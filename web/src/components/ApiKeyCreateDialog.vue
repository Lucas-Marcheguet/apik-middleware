<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import Button from 'primevue/button'
import DatePicker from 'primevue/datepicker'
import Dialog from 'primevue/dialog'
import Message from 'primevue/message'
import Select from 'primevue/select'
import SelectButton from 'primevue/selectbutton'

import { apiKeysApi } from '@/api/instances'
import type { ApiKey, ApiKeyCreate, ApiKeyCreated } from '@/api/types'
import { notifyError } from '@/utils/errors'
import { notify } from '@/utils/feedback'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{ instanceId: number; appId: number; keys: ApiKey[] }>()
const emit = defineEmits<{ created: [key: ApiKeyCreated] }>()
const visible = defineModel<boolean>({ required: true })

type Expiration = 'never' | '30' | '90' | '365' | 'custom'

const EXPIRATION_OPTIONS: { label: string; value: Expiration }[] = [
  { label: 'Never', value: 'never' },
  { label: '30 days', value: '30' },
  { label: '90 days', value: '90' },
  { label: '1 year', value: '365' },
  { label: 'Custom', value: 'custom' },
]

const expiration = ref<Expiration>('never')
const customDate = ref<Date | null>(null)
const copyFrom = ref<number | null>(null)
const saving = ref(false)
/** The raw key, shown once: the API cannot return it again. */
const created = ref<ApiKeyCreated | null>(null)
const copied = ref(false)
let copiedTimer: ReturnType<typeof setTimeout> | undefined
/** Days before today are not selectable. */
const minDate = ref(new Date())

/** Expiration date for the current choice: null = never, undefined = not picked yet. */
const copyOptions = computed(() =>
  props.keys.map((key) => ({
    label: `${key.prefix}${key.revoked_at ? ' (revoked)' : ''}`,
    value: key.id,
  })),
)

const expiresAt = computed<Date | null | undefined>(() => {
  if (expiration.value === 'never') return null
  if (expiration.value === 'custom') return customDate.value ?? undefined
  const date = new Date()
  date.setDate(date.getDate() + Number(expiration.value))
  return date
})

watch(visible, (open) => {
  if (open) {
    expiration.value = 'never'
    customDate.value = null
    copyFrom.value = null
    minDate.value = new Date(new Date().setHours(0, 0, 0, 0))
  } else {
    // Drop the secret from memory as soon as the dialog closes.
    created.value = null
    copied.value = false
  }
})

onBeforeUnmount(() => clearTimeout(copiedTimer))

async function submit() {
  const date = expiresAt.value
  if (date === undefined || (date && date.getTime() <= Date.now())) {
    notify.warn('Pick an expiration date in the future')
    return
  }
  // toISOString() is UTC with a "Z": the API requires a timezone-aware datetime.
  const body: ApiKeyCreate = date ? { expires_at: date.toISOString() } : {}
  if (copyFrom.value !== null) body.copy_permissions_from = copyFrom.value
  saving.value = true
  try {
    created.value = await apiKeysApi.create(props.instanceId, props.appId, body)
    emit('created', created.value)
  } catch (error) {
    notifyError(error)
  } finally {
    saving.value = false
  }
}

async function copyKey() {
  if (!created.value) return
  try {
    await navigator.clipboard.writeText(created.value.key)
    copied.value = true
    clearTimeout(copiedTimer)
    copiedTimer = setTimeout(() => (copied.value = false), 2000)
  } catch {
    notify.warn('Copy failed: select the key and copy it manually')
  }
}
</script>

<template>
  <Dialog
    v-model:visible="visible"
    :header="created ? 'API key created' : 'New API key'"
    modal
    :draggable="false"
    :style="{ width: '560px', maxWidth: 'calc(100vw - 32px)' }"
  >
    <template v-if="created">
      <Message severity="warn" icon="pi pi-exclamation-triangle">
        Copy this key now: it will not be shown again.
      </Message>
      <div class="secret">
        <code class="value" aria-label="API key">{{ created.key }}</code>
        <Button
          :icon="copied ? 'pi pi-check' : 'pi pi-copy'"
          :label="copied ? 'Copied' : 'Copy'"
          :severity="copied ? 'success' : 'primary'"
          size="small"
          @click="copyKey"
        />
      </div>
      <dl class="facts">
        <div>
          <dt>Expires</dt>
          <dd>{{ formatDateTime(created.expires_at, 'Never') }}</dd>
        </div>
        <div>
          <dt>Usage</dt>
          <dd>Send it in the <code>X-API-Key</code> header.</dd>
        </div>
      </dl>
    </template>

    <form v-else novalidate @submit.prevent="submit">
      <div class="field">
        <span id="api-key-expiration" class="label">Expiration</span>
        <SelectButton
          v-model="expiration"
          :options="EXPIRATION_OPTIONS"
          option-label="label"
          option-value="value"
          :allow-empty="false"
          aria-labelledby="api-key-expiration"
          class="choices"
        />
      </div>
      <div v-if="expiration === 'custom'" class="field">
        <label for="api-key-date">Expiration date and time</label>
        <DatePicker
          v-model="customDate"
          input-id="api-key-date"
          show-time
          hour-format="24"
          :min-date="minDate"
          show-icon
          fluid
        />
      </div>
      <div class="field">
        <label for="api-key-copy">Copy rights from</label>
        <Select
          v-model="copyFrom"
          input-id="api-key-copy"
          :options="copyOptions"
          option-label="label"
          option-value="value"
          placeholder="None (no rights)"
          show-clear
          fluid
        />
      </div>
      <p class="summary">
        <span class="pi pi-info-circle" aria-hidden="true" />
        <template v-if="expiresAt === null">The key never expires. Revoke it when no longer needed.</template>
        <template v-else-if="expiresAt">
          The key expires on {{ formatDateTime(expiresAt.toISOString()) }}.
        </template>
        <template v-else>Pick the expiration date.</template>
      </p>
    </form>

    <template #footer>
      <Button v-if="created" label="Done" @click="visible = false" />
      <template v-else>
        <Button label="Cancel" severity="secondary" outlined @click="visible = false" />
        <Button label="Generate key" icon="pi pi-key" :loading="saving" @click="submit" />
      </template>
    </template>
  </Dialog>
</template>

<style scoped>
.choices {
  flex-wrap: wrap;
}

.summary {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin: 18px 0 0;
  color: var(--app-muted);
}

.secret {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 16px;
  padding: 12px 12px 12px 16px;
  border: 1px dashed var(--p-primary-color);
  border-radius: 10px;
  background-color: var(--app-accent-soft);
}

.secret .value {
  flex: 1;
  min-width: 0;
  padding: 0;
  overflow-wrap: anywhere;
  font-size: 0.95rem;
  background: none;
  user-select: all;
}

.facts {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
  margin: 16px 0 0;
}

.facts dt {
  font-size: 0.8rem;
  font-weight: 500;
  color: var(--app-muted);
}

.facts dd {
  margin: 2px 0 0;
}
</style>
