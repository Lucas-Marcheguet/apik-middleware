<script setup lang="ts">
import { useRouter } from 'vue-router'
import Button from 'primevue/button'

import { instancesApi } from '@/api/instances'
import { useWorkspaceStore } from '@/stores/workspace'
import { notifyError } from '@/utils/errors'
import { confirmAction, notify } from '@/utils/feedback'
import { useInstanceContext } from './context'

const { instance, apps, isAdmin } = useInstanceContext()
const router = useRouter()
const workspace = useWorkspaceStore()

async function removeInstance() {
  const confirmed = await confirmAction({
    header: 'Delete instance',
    message: `Delete the instance "${instance.value.name}"? Its apps must be deleted first.`,
    acceptLabel: 'Delete',
  })
  if (!confirmed) return
  try {
    await instancesApi.remove(instance.value.id)
    notify.success('Instance deleted')
    workspace.refresh()
    await router.push({ name: 'instances' })
  } catch (error) {
    notifyError(error)
  }
}
</script>

<template>
  <section class="panel">
    <dl class="properties">
      <div>
        <dt>Database</dt>
        <dd class="mono">{{ instance.odoo_db }}</dd>
      </div>
      <div>
        <dt>API type</dt>
        <dd>{{ instance.api_type }}</dd>
      </div>
      <div v-if="instance.odoo_login">
        <dt>Odoo login</dt>
        <dd class="mono">{{ instance.odoo_login }}</dd>
      </div>
      <div>
        <dt>Apps</dt>
        <dd>{{ apps.length }}</dd>
      </div>
      <div>
        <dt>Odoo API key</dt>
        <dd class="muted"><span class="pi pi-lock" /> Stored encrypted, never displayed</dd>
      </div>
    </dl>
  </section>

  <section v-if="isAdmin" class="panel danger">
    <div class="panel-header">
      <h2>Danger zone</h2>
    </div>
    <div class="panel-body danger-body">
      <p class="muted">Deleting an instance cannot be undone. Its apps must be deleted first.</p>
      <Button
        icon="pi pi-trash"
        label="Delete instance"
        severity="danger"
        outlined
        @click="removeInstance"
      />
    </div>
  </section>
</template>

<style scoped>
.danger {
  border-color: color-mix(in srgb, var(--p-red-500) 40%, var(--app-border));
}

.danger-body {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.danger-body p {
  margin: 0;
}
</style>
