<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Button from 'primevue/button'
import IconField from 'primevue/iconfield'
import InputIcon from 'primevue/inputicon'
import InputText from 'primevue/inputtext'
import Divider from 'primevue/divider'
import Message from 'primevue/message'
import Password from 'primevue/password'
import ProgressSpinner from 'primevue/progressspinner'

import { authApi } from '@/api/auth'
import type { AuthProviders } from '@/api/types'
import AuthShell from '@/components/AuthShell.vue'
import { required, useValidation } from '@/composables/useValidation'
import { useAuthStore } from '@/stores/auth'
import { notifyError } from '@/utils/errors'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const loading = ref(false)
/** Null while loading, or when the call failed (the password form is then shown: the server enforces). */
const config = ref<AuthProviders | null>(null)
const configLoading = ref(true)

const providers = computed(() => config.value?.providers ?? [])
const showPassword = computed(() => config.value === null || config.value.password_login)
const noMethod = computed(() => !providers.value.length && !showPassword.value)
const showSignup = computed(() => config.value === null || config.value.signup)

const SSO_ERRORS = new Map([
  ['email_unverified', 'Your identity provider did not confirm your email address.'],
  ['invalid_state', 'The sign-in request expired. Please try again.'],
  ['provider_error', 'The identity provider reported an error. Please try again.'],
])
/** Fixed message per code: the raw query value is never rendered. */
const ssoError = computed(() => {
  const code = route.query.sso_error
  if (code === undefined) return null
  return (
    (typeof code === 'string' && SSO_ERRORS.get(code)) || 'Single sign-on failed. Please try again.'
  )
})

onMounted(async () => {
  try {
    config.value = await authApi.providers()
  } catch {
    config.value = null
  } finally {
    configLoading.value = false
  }
  // The form is only rendered once loading ends: `autofocus` has already run by then.
  await nextTick()
  document.getElementById('login-username')?.focus()
})

function ssoLogin(providerId: string) {
  window.location.assign(authApi.ssoLoginUrl(providerId))
}
const form = reactive({ username: '', password: '' })

const { errors, validate, validateField } = useValidation<keyof typeof form>(() => ({
  username: [required(() => form.username, 'Username is required')],
  password: [required(() => form.password, 'Password is required')],
}))

/** Only follow local redirects, never an absolute URL from the query string. */
function redirectTarget(): string {
  const redirect = route.query.redirect
  return typeof redirect === 'string' && redirect.startsWith('/') && !redirect.startsWith('//')
    ? redirect
    : '/'
}

async function submit() {
  if (!validate()) return
  loading.value = true
  try {
    await auth.login(form.username, form.password)
    await router.replace(redirectTarget())
  } catch (error) {
    notifyError(error)
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <AuthShell title="Welcome back" subtitle="Sign in to manage your Odoo instances and API keys.">
    <div v-if="configLoading" class="config-loading" aria-busy="true">
      <ProgressSpinner style="width: 32px; height: 32px" stroke-width="4" />
    </div>
    <template v-else>
      <Message v-if="ssoError" severity="error" class="sso-error">{{ ssoError }}</Message>
      <div v-if="providers.length" class="providers">
        <Button
          v-for="provider in providers"
          :key="provider.id"
          type="button"
          :label="`Sign in with ${provider.name}`"
          icon="pi pi-external-link"
          severity="secondary"
          outlined
          fluid
          @click="ssoLogin(provider.id)"
        />
      </div>
      <Message v-if="noMethod" severity="warn">
        No sign-in method is configured. Contact your administrator.
      </Message>
      <Divider v-if="providers.length && showPassword" align="center">or</Divider>
      <form v-if="showPassword" novalidate @submit.prevent="submit">
        <div class="field">
          <label for="login-username">Username</label>
          <IconField>
            <InputIcon class="pi pi-user" />
            <InputText
              id="login-username"
              v-model="form.username"
              :invalid="!!errors.username"
              autocomplete="username"
              fluid
              @blur="validateField('username')"
            />
          </IconField>
          <Message v-if="errors.username" severity="error" size="small" variant="simple">
            {{ errors.username }}
          </Message>
        </div>
        <div class="field">
          <label for="login-password">Password</label>
          <IconField>
            <InputIcon class="pi pi-lock" />
            <Password
              v-model="form.password"
              input-id="login-password"
              :input-props="{ autocomplete: 'current-password' }"
              :invalid="!!errors.password"
              :feedback="false"
              toggle-mask
              fluid
              @blur="validateField('password')"
            />
          </IconField>
          <Message v-if="errors.password" severity="error" size="small" variant="simple">
            {{ errors.password }}
          </Message>
        </div>
        <Button
          type="submit"
          label="Sign in"
          icon="pi pi-sign-in"
          :loading="loading"
          fluid
          class="submit"
        />
      </form>
    </template>
    <template v-if="!configLoading && showSignup" #footer>
      No account yet?
      <RouterLink :to="{ name: 'signup' }">Create one</RouterLink>
    </template>
  </AuthShell>
</template>

<style scoped>
.config-loading {
  display: flex;
  justify-content: center;
  padding: 24px 0;
}

.sso-error {
  margin-bottom: 16px;
}

.providers {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.submit {
  margin-top: 24px;
}
</style>
