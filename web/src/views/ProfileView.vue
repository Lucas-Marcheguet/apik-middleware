<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import Avatar from 'primevue/avatar'
import Button from 'primevue/button'
import SelectButton from 'primevue/selectbutton'

import LoadingOverlay from '@/components/LoadingOverlay.vue'
import PageHeader from '@/components/PageHeader.vue'
import { useColorScheme } from '@/composables/useColorScheme'
import { useAuthStore } from '@/stores/auth'
import { notifyError } from '@/utils/errors'
import { formatDateTime } from '@/utils/format'

const auth = useAuthStore()
const router = useRouter()
const { scheme } = useColorScheme()
const loading = ref(false)

const schemeOptions = [
  { label: 'Light', value: 'light', icon: 'pi pi-sun' },
  { label: 'Dark', value: 'dark', icon: 'pi pi-moon' },
]

const initial = computed(() => auth.user?.username.charAt(0).toUpperCase() ?? '?')

async function signOut() {
  await auth.logout()
  await router.push({ name: 'login' })
}

onMounted(async () => {
  loading.value = true
  try {
    await auth.fetchMe()
  } catch (error) {
    notifyError(error)
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <div>
    <PageHeader title="Profile">
      <template #subtitle>Your account and preferences.</template>
      <template #actions>
        <Button
          icon="pi pi-sign-out"
          label="Sign out"
          severity="secondary"
          outlined
          @click="signOut"
        />
      </template>
    </PageHeader>

    <LoadingOverlay :loading="loading">
      <section class="panel identity">
        <Avatar :label="initial" size="xlarge" shape="circle" class="avatar" />
        <div class="who">
          <h2>{{ auth.user?.username }}</h2>
          <p class="muted">{{ auth.user?.email }}</p>
        </div>
        <div class="session">
          <span class="muted">Session expires</span>
          <span>{{ formatDateTime(auth.expiresAt) }}</span>
        </div>
        <!-- TODO: profile edition and password change — no API endpoint yet. -->
      </section>

      <section class="panel setting">
        <div class="setting-text">
          <h2>Appearance</h2>
          <span class="muted">Stored in this browser only.</span>
        </div>
        <SelectButton
          v-model="scheme"
          :options="schemeOptions"
          option-label="label"
          option-value="value"
          :allow-empty="false"
          aria-label="Color scheme"
        >
          <template #option="{ option }">
            <span :class="option.icon" aria-hidden="true" />
            <span>{{ option.label }}</span>
          </template>
        </SelectButton>
      </section>
    </LoadingOverlay>
  </div>
</template>

<style scoped>
.identity {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 16px;
  padding: 24px 20px;
}

.who {
  flex: 1;
  min-width: 0;
}

.who h2 {
  font-size: 1.2rem;
  font-weight: 700;
}

.who p {
  margin: 2px 0 0;
  overflow-wrap: anywhere;
}

.avatar.p-avatar {
  font-weight: 600;
  color: var(--p-primary-contrast-color);
  background-color: var(--p-primary-color);
}

.session {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  font-size: 0.9rem;
}

.setting {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  padding: 16px 20px;
}

.setting-text {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 10px;
}

.setting-text h2 {
  font-size: 1.05rem;
  font-weight: 600;
}

@media (max-width: 720px) {
  .session {
    align-items: flex-start;
    width: 100%;
  }
}
</style>
