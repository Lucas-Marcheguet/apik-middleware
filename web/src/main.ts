import { createApp } from 'vue'
import { createPinia } from 'pinia'
import PrimeVue from 'primevue/config'
import ConfirmationService from 'primevue/confirmationservice'
import ToastService from 'primevue/toastservice'
import 'primeicons/primeicons.css'

import './assets/main.css'
import App from './App.vue'
import router from './router'
import { configureClient } from './api/client'
// Imported for its side effect: applies the color scheme before mount.
import './composables/useColorScheme'
import { useAuthStore } from './stores/auth'
import { AppPreset, DARK_MODE_CLASS } from './theme'
import { configureFeedback, notify } from './utils/feedback'

const app = createApp(App)

app.use(createPinia())
app.use(router)
app.use(PrimeVue, {
  theme: {
    preset: AppPreset,
    // Dark mode follows the class set by useColorScheme, not the OS media query.
    options: { darkModeSelector: `.${DARK_MODE_CLASS}` },
  },
})
app.use(ToastService)
app.use(ConfirmationService)

// Toasts and confirmations are also raised outside components (API client, utils).
configureFeedback({
  toast: app.config.globalProperties.$toast,
  confirm: app.config.globalProperties.$confirm,
})

const auth = useAuthStore()
configureClient({
  getToken: () => auth.token,
  // The API answered 401 to an authenticated call: the session is gone.
  onUnauthorized: () => {
    auth.clearSession()
    const current = router.currentRoute.value
    if (current.meta.requiresAuth) {
      notify.warn('Your session has expired, please sign in again.')
      router.push({ name: 'login', query: { redirect: current.fullPath } })
    }
  },
})

app.mount('#app')
