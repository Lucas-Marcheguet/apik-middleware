import { ref } from 'vue'
import { defineStore } from 'pinia'

import { authApi } from '@/api/auth'
import type { User } from '@/api/types'

const STORAGE_KEY = 'apik-middleware-ui.session'

interface StoredSession {
  token: string
  expiresAt: string
}

// Storage can be unavailable (private mode, blocked site data): never fail on it.
function readSession(): StoredSession | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    return raw ? (JSON.parse(raw) as StoredSession) : null
  } catch {
    return null
  }
}

function writeSession(session: StoredSession | null): void {
  try {
    if (session) localStorage.setItem(STORAGE_KEY, JSON.stringify(session))
    else localStorage.removeItem(STORAGE_KEY)
  } catch {
    // The session then only lives in memory, until the page is reloaded.
  }
}

export const useAuthStore = defineStore('auth', () => {
  const stored = readSession()
  const token = ref<string | null>(stored?.token ?? null)
  const expiresAt = ref<string | null>(stored?.expiresAt ?? null)
  const user = ref<User | null>(null)

  /** A function, not a computed: the expiry depends on the current time. */
  function hasValidSession(): boolean {
    if (!token.value || !expiresAt.value) return false
    return new Date(expiresAt.value).getTime() > Date.now()
  }

  function clearSession(): void {
    token.value = null
    expiresAt.value = null
    user.value = null
    writeSession(null)
  }

  async function fetchMe(): Promise<User> {
    user.value = await authApi.me()
    return user.value
  }

  async function login(username: string, password: string): Promise<void> {
    const response = await authApi.login({ username, password })
    await startSession(response.access_token, response.expires_at)
  }

  /** Store a session received from the API (password or SSO login) and load the user. */
  async function startSession(accessToken: string, expires: string): Promise<void> {
    token.value = accessToken
    expiresAt.value = expires
    writeSession({ token: accessToken, expiresAt: expires })
    await fetchMe()
  }

  async function logout(): Promise<void> {
    try {
      if (hasValidSession()) await authApi.logout()
    } catch {
      // The session is dropped locally even if the API call fails.
    } finally {
      clearSession()
    }
  }

  return { token, expiresAt, user, hasValidSession, clearSession, fetchMe, login, startSession, logout }
})
