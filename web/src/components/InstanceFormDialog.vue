<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Message from 'primevue/message'
import Password from 'primevue/password'
import SelectButton from 'primevue/selectbutton'

import { instancesApi } from '@/api/instances'
import { API_TYPES, type ApiType, type Instance, type InstanceUpdate } from '@/api/types'
import { pattern, required, useValidation, type Rules } from '@/composables/useValidation'
import { notifyError } from '@/utils/errors'

/** Create mode when `instance` is null, edit mode otherwise. */
const props = defineProps<{ instance: Instance | null }>()
const emit = defineEmits<{ saved: [instance: Instance] }>()
const visible = defineModel<boolean>({ required: true })

const isEdit = computed(() => props.instance !== null)

const saving = ref(false)
const form = reactive({
  name: '',
  odoo_db: '',
  url: '',
  api_type: 'json-2' as ApiType,
  api_key: '',
  odoo_login: '',
})
const apiTypeOptions = [...API_TYPES]

// Same pattern as the API (src/schemas/instances/instance.py).
const URL_PATTERN = /^https?:\/\/\S+$/
// Bound rather than written in the template: vue-tsc mis-parses a static
// attribute containing "//", which breaks type-checking of the template.
const URL_PLACEHOLDER = 'https://example.odoo.com'

const { errors, validate, validateField, clear } = useValidation(
  (): Rules<keyof typeof form> => ({
    name: [required(() => form.name, 'Name is required')],
    odoo_db: [required(() => form.odoo_db, 'Database is required')],
    url: [
      required(() => form.url, 'URL is required'),
      pattern(() => form.url, URL_PATTERN, 'Must start with http:// or https://'),
    ],
    api_type: [required(() => form.api_type, 'API type is required')],
    odoo_login:
      form.api_type === 'xmlrpc'
        ? [required(() => form.odoo_login.trim(), 'Odoo login is required')]
        : [],
    // Write-only on the API side: only required at creation.
    api_key: isEdit.value ? [] : [required(() => form.api_key, 'Odoo API key is required')],
  }),
)

watch(visible, (open) => {
  if (!open) return
  const source = props.instance
  form.name = source?.name ?? ''
  form.odoo_db = source?.odoo_db ?? ''
  form.url = source?.url ?? ''
  form.api_type = source?.api_type ?? 'json-2'
  form.api_key = ''
  form.odoo_login = source?.odoo_login ?? ''
  clear()
})

/** PATCH body: only the changed fields (the API rejects explicit nulls). */
function changes(instance: Instance): InstanceUpdate {
  const body: InstanceUpdate = {}
  if (form.name !== instance.name) body.name = form.name
  if (form.odoo_db !== instance.odoo_db) body.odoo_db = form.odoo_db
  if (form.url !== instance.url) body.url = form.url
  if (form.api_type !== instance.api_type) body.api_type = form.api_type
  if (form.api_key) body.api_key = form.api_key
  // The API requires the login in the same body as a switch to xmlrpc.
  if (form.api_type === 'xmlrpc') {
    const login = form.odoo_login.trim()
    if (login !== (instance.odoo_login ?? '') || instance.api_type !== 'xmlrpc') {
      body.odoo_login = login
    }
  }
  return body
}

async function submit() {
  if (!validate()) return
  saving.value = true
  try {
    let saved: Instance
    if (props.instance) {
      const body = changes(props.instance)
      saved = Object.keys(body).length
        ? await instancesApi.update(props.instance.id, body)
        : props.instance
    } else {
      const { odoo_login, ...base } = form
      saved = await instancesApi.create(
        form.api_type === 'xmlrpc' ? { ...base, odoo_login: odoo_login.trim() } : base,
      )
    }
    emit('saved', saved)
    visible.value = false
  } catch (error) {
    notifyError(error)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Dialog
    v-model:visible="visible"
    :header="isEdit ? 'Edit instance' : 'New instance'"
    modal
    :draggable="false"
    :style="{ width: '520px', maxWidth: 'calc(100vw - 32px)' }"
  >
    <form novalidate @submit.prevent="submit">
      <div class="field">
        <label for="instance-name">Name</label>
        <InputText
          id="instance-name"
          v-model="form.name"
          :invalid="!!errors.name"
          fluid
          @blur="validateField('name')"
        />
        <Message v-if="errors.name" severity="error" size="small" variant="simple">
          {{ errors.name }}
        </Message>
      </div>
      <div class="field">
        <label for="instance-url">Odoo URL</label>
        <InputText
          id="instance-url"
          v-model="form.url"
          :placeholder="URL_PLACEHOLDER"
          :invalid="!!errors.url"
          fluid
          @blur="validateField('url')"
        />
        <Message v-if="errors.url" severity="error" size="small" variant="simple">
          {{ errors.url }}
        </Message>
        <small v-else class="field-hint">Base URL of the Odoo server, with http:// or https://.</small>
      </div>
      <div class="field">
        <label for="instance-db">Odoo database</label>
        <InputText
          id="instance-db"
          v-model="form.odoo_db"
          :invalid="!!errors.odoo_db"
          fluid
          @blur="validateField('odoo_db')"
        />
        <Message v-if="errors.odoo_db" severity="error" size="small" variant="simple">
          {{ errors.odoo_db }}
        </Message>
      </div>
      <div class="field">
        <label id="instance-api-type">API type</label>
        <SelectButton
          v-model="form.api_type"
          :options="apiTypeOptions"
          :allow-empty="false"
          aria-labelledby="instance-api-type"
        />
        <Message v-if="errors.api_type" severity="error" size="small" variant="simple">
          {{ errors.api_type }}
        </Message>
        <small v-else class="field-hint">Protocol used to call the Odoo external API.</small>
      </div>
      <div v-if="form.api_type === 'xmlrpc'" class="field">
        <label for="instance-odoo-login">Odoo login</label>
        <InputText
          id="instance-odoo-login"
          v-model="form.odoo_login"
          autocomplete="off"
          :invalid="!!errors.odoo_login"
          fluid
          @blur="validateField('odoo_login')"
        />
        <Message v-if="errors.odoo_login" severity="error" size="small" variant="simple">
          {{ errors.odoo_login }}
        </Message>
        <small v-else class="field-hint">Odoo user the API key belongs to (XML-RPC only).</small>
      </div>
      <div class="field">
        <label for="instance-api-key">Odoo API key</label>
        <Password
          v-model="form.api_key"
          input-id="instance-api-key"
          :input-props="{ autocomplete: 'off' }"
          :placeholder="isEdit ? 'Leave empty to keep the current key' : ''"
          :invalid="!!errors.api_key"
          :feedback="false"
          toggle-mask
          fluid
          @blur="validateField('api_key')"
        />
        <Message v-if="errors.api_key" severity="error" size="small" variant="simple">
          {{ errors.api_key }}
        </Message>
        <small v-else class="field-hint">
          <span class="pi pi-lock" aria-hidden="true" /> Stored encrypted and never displayed again.
        </small>
      </div>
      <!-- Hidden submit button: Enter in a field submits the form. -->
      <button type="submit" hidden />
    </form>
    <template #footer>
      <Button label="Cancel" severity="secondary" outlined @click="visible = false" />
      <Button :label="isEdit ? 'Save' : 'Create'" :loading="saving" @click="submit" />
    </template>
  </Dialog>
</template>
