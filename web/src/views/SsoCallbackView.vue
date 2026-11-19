<script setup lang="ts">
/** Landing page of the SSO redirect: `#token=...&expires_at=...` in the URL fragment. */
import { onMounted } from 'vue'
import { useRouter } from 'vue-router'
import ProgressSpinner from 'primevue/progressspinner'

import AuthShell from '@/components/AuthShell.vue'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const router = useRouter()

onMounted(async () => {
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ''))
  const token = params.get('token')
  const expiresAt = params.get('expires_at')
  // Clear the fragment before anything else: the token must not stay in the URL or history.
  // vue-router keeps the current location in history.state: rewrite it too.
  const path = window.location.pathname + window.location.search
  history.replaceState({ ...history.state, current: path }, '', path)

  if (!token || !expiresAt || Number.isNaN(Date.parse(expiresAt))) {
    await router.replace({ name: 'login', query: { sso_error: 'unknown' } })
    return
  }
  try {
    await auth.startSession(token, expiresAt)
  } catch {
    auth.clearSession()
    await router.replace({ name: 'login', query: { sso_error: 'unknown' } })
    return
  }
  // Same destination as a password login without a ?redirect= target.
  await router.replace('/')
})
</script>

<template>
  <AuthShell title="Signing in" subtitle="Completing your sign-in...">
    <div class="wait" aria-busy="true">
      <ProgressSpinner style="width: 32px; height: 32px" stroke-width="4" />
    </div>
  </AuthShell>
</template>

<style scoped>
.wait {
  display: flex;
  justify-content: center;
}
</style>
