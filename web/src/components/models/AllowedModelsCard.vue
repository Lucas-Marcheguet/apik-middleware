<script setup lang="ts">
/** Models apps may call on the instance: admins add and remove, members read. */
import { computed, ref } from 'vue'
import Button from 'primevue/button'
import Column from 'primevue/column'
import DataTable from 'primevue/datatable'
import Tag from 'primevue/tag'

import { modelsApi } from '@/api/instances'
import type { CatalogueModel } from '@/api/types'
import EmptyState from '@/components/EmptyState.vue'
import AddModelsDialog from '@/components/models/AddModelsDialog.vue'
import { notifyError } from '@/utils/errors'
import { confirmAction, notify } from '@/utils/feedback'

const props = defineProps<{
  instanceId: number
  isAdmin: boolean
  models: CatalogueModel[]
  loading: boolean
}>()
const emit = defineEmits<{ changed: [] }>()

const allowed = computed(() => props.models.filter((m) => m.is_allowed))
const addDialog = ref(false)
const removingId = ref<number | null>(null)

async function remove(model: CatalogueModel) {
  const keyCount = model.key_count ?? 0
  if (keyCount > 0) {
    const confirmed = await confirmAction({
      header: 'Remove model',
      message:
        `${keyCount} ${keyCount === 1 ? 'key has' : 'keys have'} rights on this model. ` +
        'They stay stored but are inactive until the model is allowed again.',
      acceptLabel: 'Remove',
    })
    if (!confirmed) return
  }
  removingId.value = model.id
  try {
    await modelsApi.setAllowed(props.instanceId, [model.id], false)
    notify.success(`${model.model} removed from the allowed models`)
    emit('changed')
  } catch (error) {
    notifyError(error)
  } finally {
    removingId.value = null
  }
}
</script>

<template>
  <section class="panel">
    <div class="panel-header">
      <h2>Models allowed for apps <span class="count">{{ allowed.length }}</span></h2>
      <Button
        v-if="isAdmin"
        icon="pi pi-plus"
        label="Add models"
        size="small"
        @click="addDialog = true"
      />
    </div>
    <p class="panel-body help">
      Apps on this instance can only call these models. Key rights are set per model, on each key.
    </p>

    <EmptyState
      v-if="!loading && !allowed.length"
      icon="pi-lock"
      title="No model is allowed yet: apps cannot call anything. Add the models your apps need."
    />
    <DataTable v-else :value="allowed" data-key="id" :loading="loading">
      <Column field="model" header="Technical name" style="min-width: 220px">
        <template #body="{ data }">
          <span class="mono primary">{{ data.model }}</span>
          <Tag
            v-if="!data.is_available"
            value="unavailable"
            severity="warn"
            class="unavailable-tag"
          />
        </template>
      </Column>
      <Column field="name" header="Label" header-class="hide-sm" body-class="hide-sm">
        <template #body="{ data }">{{ data.name ?? '—' }}</template>
      </Column>
      <Column v-if="isAdmin" header="Keys with rights" style="width: 160px">
        <template #body="{ data }">{{ data.key_count ?? 0 }}</template>
      </Column>
      <Column
        v-if="isAdmin"
        header-class="col-actions"
        body-class="col-actions"
        style="width: 120px"
      >
        <template #header><span class="sr-only">Actions</span></template>
        <template #body="{ data }">
          <Button
            label="Remove"
            :aria-label="`Remove ${data.model}`"
            size="small"
            severity="danger"
            text
            :loading="removingId === data.id"
            @click="remove(data as CatalogueModel)"
          />
        </template>
      </Column>
    </DataTable>

    <AddModelsDialog
      v-if="isAdmin"
      v-model:visible="addDialog"
      :instance-id="instanceId"
      :models="models"
      @changed="emit('changed')"
    />
  </section>
</template>

<style scoped>
.help {
  margin: 0;
  color: var(--p-text-muted-color);
}

.unavailable-tag {
  margin-left: 8px;
}
</style>
