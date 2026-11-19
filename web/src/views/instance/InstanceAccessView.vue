<script setup lang="ts">
import { computed } from 'vue'

import AppMembersTable from '@/components/access/AppMembersTable.vue'
import MembersPanel from '@/components/MembersPanel.vue'
import { membersApi } from '@/api/instances'
import type { Member } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { useWorkspaceStore } from '@/stores/workspace'
import { useInstanceContext } from './context'

const { instanceId, isAdmin, reloadAll } = useInstanceContext()
const auth = useAuthStore()
const workspace = useWorkspaceStore()

/** Rebuilt only when the instance changes: MembersPanel reloads when `load` changes. */
const adminCalls = computed(() => {
  const id = instanceId.value
  return {
    load: () => membersApi.listAdmins(id),
    add: (user: string) => membersApi.addAdmin(id, user),
    remove: (userId: number) => membersApi.removeAdmin(id, userId),
  }
})

/** Removing yourself as admin: you may now be a plain member, or have no access. */
async function onAdminRemoved(member: Member) {
  if (member.id !== auth.user?.id) return
  workspace.refresh()
  // The layout redirects to the apps section once the role is no longer admin.
  await reloadAll()
}
</script>

<template>
  <div v-if="auth.user && isAdmin" class="access">
    <section class="block">
      <p class="help">
        Admins manage this instance: apps, models, keys, debug mode, and who has access.
      </p>
      <MembersPanel
        title="Admins"
        :load="adminCalls.load"
        :add="adminCalls.add"
        :remove="adminCalls.remove"
        :current-user-id="auth.user.id"
        @removed="onAdminRemoved"
      />
    </section>

    <section class="block">
      <p class="help">
        App members see only the apps they belong to, and those apps' logs (without request
        bodies).
      </p>
      <AppMembersTable :instance-id="instanceId" />
    </section>
  </div>
</template>

<style scoped>
.block + .block {
  margin-top: 32px;
}

.help {
  margin: 0 0 12px;
  color: var(--app-muted);
}
</style>
