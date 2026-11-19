<script setup lang="ts">
/**
 * Models section: allowed models first, the full Odoo catalogue below.
 * One fetch here feeds both cards, so they always show the same data.
 */
import { ref, watch } from 'vue'

import { modelsApi } from '@/api/instances'
import type { CatalogueModel } from '@/api/types'
import AllowedModelsCard from '@/components/models/AllowedModelsCard.vue'
import CatalogueCard from '@/components/models/CatalogueCard.vue'
import { notifyError } from '@/utils/errors'
import { useInstanceContext } from './context'

const { instance, instanceId, isAdmin, reloadInstance } = useInstanceContext()

const models = ref<CatalogueModel[]>([])
const loading = ref(false)

// Request-order guard: only the latest reload may update the cards.
let reloadSeq = 0

async function reload() {
  const seq = ++reloadSeq
  loading.value = true
  try {
    const list = await modelsApi.list(instanceId.value)
    if (seq === reloadSeq) models.value = list
  } catch (error) {
    if (seq === reloadSeq) notifyError(error)
  } finally {
    if (seq === reloadSeq) loading.value = false
  }
}

async function onSynced() {
  await Promise.all([reload(), reloadInstance()])
}

// syncedAt changes after any successful sync, including the one an instance
// edit triggers: the catalogue is then reloaded.
watch([instanceId, () => instance.value.models_synced_at], reload, { immediate: true })
</script>

<template>
  <div class="models-section">
    <AllowedModelsCard
      :instance-id="instanceId"
      :is-admin="isAdmin"
      :models="models"
      :loading="loading"
      @changed="reload"
    />
    <CatalogueCard
      :instance-id="instanceId"
      :is-admin="isAdmin"
      :models="models"
      :loading="loading"
      :synced-at="instance.models_synced_at"
      :sync-error="instance.models_sync_error"
      @changed="reload"
      @synced="onSynced"
    />
  </div>
</template>

<style scoped>
.models-section {
  display: flex;
  flex-direction: column;
  gap: 24px;
}
</style>
