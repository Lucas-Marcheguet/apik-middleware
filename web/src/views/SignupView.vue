<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import Button from 'primevue/button'
import IconField from 'primevue/iconfield'
import InputIcon from 'primevue/inputicon'
import InputText from 'primevue/inputtext'
import Message from 'primevue/message'
import Password from 'primevue/password'

import { authApi } from '@/api/auth'
import AuthShell from '@/components/AuthShell.vue'
import { check, pattern, required, useValidation } from '@/composables/useValidation'
import { useAuthStore } from '@/stores/auth'
import { notifyError } from '@/utils/errors'
import { notify } from '@/utils/feedback'

const auth = useAuthStore()
const router = useRouter()

const loading = ref(false)
const form = reactive({ username: '', email: '', password: '', confirm: '' })

// Same shape check as the API (src/schemas/auth/signup.py).
const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]+$/

const { errors, validate, validateField } = useValidation<keyof typeof form>(() => ({
  username: [required(() => form.username, 'Username is required')],
  email: [
    required(() => form.email, 'Email is required'),
    pattern(() => form.email, EMAIL_PATTERN, 'Invalid email address'),
  ],
  // TODO: password policy — not defined by the API yet (any non-empty value).
  password: [required(() => form.password, 'Password is required')],
  confirm: [
    required(() => form.confirm, 'Please confirm the password'),
    check(() => form.confirm === form.password, 'Passwords do not match'),
  ],
}))

async function submit() {
  if (!validate()) return
  loading.value = true
  try {
    await authApi.signup({ username: form.username, email: form.email, password: form.password })
  } catch (error) {
    notifyError(error)
    loading.value = false
    return
  }
  // Account created: sign in right away.
  try {
    await auth.login(form.username, form.password)
    notify.success('Account created')
    await router.replace({ name: 'instances' })
  } catch (error) {
    notifyError(error)
    await router.replace({ name: 'login' })
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <AuthShell title="Create an account" subtitle="It only takes a minute.">
    <form novalidate @submit.prevent="submit">
      <div class="field">
        <label for="signup-username">Username</label>
        <IconField>
          <InputIcon class="pi pi-user" />
          <InputText
            id="signup-username"
            v-model="form.username"
            :invalid="!!errors.username"
            autocomplete="username"
            autofocus
            fluid
            @blur="validateField('username')"
          />
        </IconField>
        <Message v-if="errors.username" severity="error" size="small" variant="simple">
          {{ errors.username }}
        </Message>
      </div>
      <div class="field">
        <label for="signup-email">Email</label>
        <IconField>
          <InputIcon class="pi pi-envelope" />
          <InputText
            id="signup-email"
            v-model="form.email"
            type="email"
            :invalid="!!errors.email"
            autocomplete="email"
            fluid
            @blur="validateField('email')"
          />
        </IconField>
        <Message v-if="errors.email" severity="error" size="small" variant="simple">
          {{ errors.email }}
        </Message>
      </div>
      <div class="field">
        <label for="signup-password">Password</label>
        <IconField>
          <InputIcon class="pi pi-lock" />
          <Password
            v-model="form.password"
            input-id="signup-password"
            :input-props="{ autocomplete: 'new-password' }"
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
      <div class="field">
        <label for="signup-confirm">Confirm password</label>
        <IconField>
          <InputIcon class="pi pi-lock" />
          <Password
            v-model="form.confirm"
            input-id="signup-confirm"
            :input-props="{ autocomplete: 'new-password' }"
            :invalid="!!errors.confirm"
            :feedback="false"
            toggle-mask
            fluid
            @blur="validateField('confirm')"
          />
        </IconField>
        <Message v-if="errors.confirm" severity="error" size="small" variant="simple">
          {{ errors.confirm }}
        </Message>
      </div>
      <Button type="submit" label="Create account" :loading="loading" fluid class="submit" />
    </form>
    <template #footer>
      Already have an account?
      <RouterLink :to="{ name: 'login' }">Sign in</RouterLink>
    </template>
  </AuthShell>
</template>

<style scoped>
.submit {
  margin-top: 24px;
}
</style>
