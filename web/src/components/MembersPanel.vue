<script setup lang="ts">
/**
 * A list of users (instance admins or app members) with add and remove.
 * The caller supplies the API calls, so the same panel serves both lists.
 * Users are added by username or email (existing accounts only).
 */
import { ref, watch } from 'vue'
import Button from 'primevue/button'
import Column from 'primevue/column'
import DataTable from 'primevue/datatable'
import InputText from 'primevue/inputtext'
import Tag from 'primevue/tag'

import EmptyState from '@/components/EmptyState.vue'
import type { Member } from '@/api/types'
import { notifyError } from '@/utils/errors'
import { confirmAction, notify } from '@/utils/feedback'

const props = defineProps<{
  title: string
  load: () => Promise<Member[]>
  add: (user: string) => Promise<Member>
  remove: (userId: number) => Promise<void>
  currentUserId: number
  /** Shown when the list is empty. */
  emptyText?: string
}>()

const emit = defineEmits<{ added: [member: Member]; removed: [member: Member] }>()

const members = ref<Member[]>([])
const loading = ref(false)
const identifier = ref('')
const adding = ref(false)

async function reload() {
  loading.value = true
  try {
    members.value = await props.load()
  } catch (error) {
    notifyError(error)
  } finally {
    loading.value = false
  }
}

async function submit() {
  const user = identifier.value.trim()
  if (!user) return
  adding.value = true
  try {
    const member = await props.add(user)
    members.value.push(member)
    identifier.value = ''
    notify.success(`${member.username} added`)
    emit('added', member)
  } catch (error) {
    // 404 unknown user, 409 already in the list: the API message says which.
    notifyError(error)
  } finally {
    adding.value = false
  }
}

async function removeMember(member: Member) {
  const self = member.id === props.currentUserId
  const confirmed = await confirmAction({
    header: `Remove from ${props.title.toLowerCase()}`,
    message: self
      ? `Remove yourself from ${props.title.toLowerCase()}? You may lose access to this page.`
      : `Remove ${member.username} from ${props.title.toLowerCase()}?`,
    acceptLabel: 'Remove',
  })
  if (!confirmed) return
  try {
    await props.remove(member.id)
    members.value = members.value.filter((m) => m.id !== member.id)
    notify.success(`${member.username} removed`)
    emit('removed', member)
  } catch (error) {
    // 409 when removing the last admin of an instance.
    notifyError(error)
  }
}

// Reload when the caller points the panel at another instance or app.
watch(() => props.load, reload, { immediate: true })
</script>

<template>
  <section class="panel">
    <div class="panel-header">
      <h2>{{ title }} <span class="count">{{ members.length }}</span></h2>
    </div>

    <form class="panel-body add-form" @submit.prevent="submit">
      <InputText
        v-model="identifier"
        placeholder="Username or email"
        aria-label="Username or email of the user to add"
        autocomplete="off"
        class="add-input"
      />
      <Button
        type="submit"
        icon="pi pi-user-plus"
        label="Add"
        :loading="adding"
        :disabled="!identifier.trim()"
      />
    </form>

    <EmptyState
      v-if="!loading && !members.length"
      icon="pi-users"
      :title="emptyText ?? 'Nobody yet'"
    />

    <DataTable v-else :value="members" data-key="id" :loading="loading">
      <Column field="username" header="User" style="min-width: 160px">
        <template #body="{ data }">
          <div class="name-cell">
            <span class="primary">{{ data.username }}</span>
            <Tag v-if="data.id === currentUserId" value="You" severity="secondary" />
          </div>
        </template>
      </Column>
      <Column field="email" header="Email" header-class="hide-sm" body-class="hide-sm" />
      <Column header-class="col-actions" body-class="col-actions" style="width: 120px">
        <template #header><span class="sr-only">Actions</span></template>
        <template #body="{ data }">
          <Button
            icon="pi pi-user-minus"
            label="Remove"
            :aria-label="`Remove ${data.username}`"
            class="label-hide-sm"
            severity="danger"
            text
            size="small"
            @click="removeMember(data as Member)"
          />
        </template>
      </Column>
    </DataTable>
  </section>
</template>

<style scoped>
.add-form {
  display: flex;
  gap: 8px;
  border-bottom: 1px solid var(--app-border);
}

.add-input {
  flex: 1;
  max-width: 360px;
}
</style>
