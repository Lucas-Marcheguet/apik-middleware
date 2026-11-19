<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Message from 'primevue/message'
import ToggleSwitch from 'primevue/toggleswitch'

import { appsApi } from '@/api/instances'
import type { App, AppUpdate } from '@/api/types'
import { required, useValidation } from '@/composables/useValidation'
import { notifyError } from '@/utils/errors'

/** Create mode when `app` is null, edit mode otherwise. */
const props = defineProps<{ instanceId: number; app: App | null }>()
const emit = defineEmits<{ saved: [app: App] }>()
const visible = defineModel<boolean>({ required: true })

const isEdit = computed(() => props.app !== null)

const saving = ref(false)
const form = reactive({ name: '', is_active: true })

const { errors, validate, validateField, clear } = useValidation<'name'>(() => ({
  name: [required(() => form.name, 'Name is required')],
}))

watch(visible, (open) => {
  if (!open) return
  form.name = props.app?.name ?? ''
  form.is_active = props.app?.is_active ?? true
  clear()
})

async function submit() {
  if (!validate()) return
  saving.value = true
  try {
    let saved: App
    if (props.app) {
      const body: AppUpdate = {}
      if (form.name !== props.app.name) body.name = form.name
      if (form.is_active !== props.app.is_active) body.is_active = form.is_active
      saved = Object.keys(body).length
        ? await appsApi.update(props.instanceId, props.app.id, body)
        : props.app
    } else {
      saved = await appsApi.create(props.instanceId, { ...form })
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
    :header="isEdit ? 'Edit app' : 'New app'"
    modal
    :draggable="false"
    :style="{ width: '440px', maxWidth: 'calc(100vw - 32px)' }"
  >
    <form novalidate @submit.prevent="submit">
      <div class="field">
        <label for="app-name">Name</label>
        <InputText
          id="app-name"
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
        <label for="app-active">Active</label>
        <ToggleSwitch v-model="form.is_active" input-id="app-active" />
        <small class="field-hint">
          Requests made with the keys of a disabled app are rejected (403).
        </small>
      </div>
      <button type="submit" hidden />
    </form>
    <template #footer>
      <Button label="Cancel" severity="secondary" outlined @click="visible = false" />
      <Button :label="isEdit ? 'Save' : 'Create'" :loading="saving" @click="submit" />
    </template>
  </Dialog>
</template>
