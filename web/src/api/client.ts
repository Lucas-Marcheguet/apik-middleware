import type { ApiErrorBody } from './types'

const BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '/api').replace(/\/$/, '')

/** Public base URL of the API (no trailing slash): origin included unless VITE_API_BASE_URL is absolute. */
export const API_SERVER_URL = /^https?:\/\//i.test(BASE_URL)
  ? BASE_URL
  : `${window.location.origin}${BASE_URL}`

/** HTTP error returned by the API, with its parsed body. */
export class ApiError extends Error {
  readonly status: number
  readonly body: ApiErrorBody
  /** True when the client already reacted (expired session -> login page). */
  readonly handled: boolean

  constructor(status: number, body: ApiErrorBody, handled = false) {
    super(ApiError.describe(status, body))
    this.name = 'ApiError'
    this.status = status
    this.body = body
    this.handled = handled
  }

  /** Human readable message, including the 422 field details. */
  private static describe(status: number, body: ApiErrorBody): string {
    // 502-504 without an API body: the dev proxy (or a gateway) cannot reach the API.
    const fallback = [502, 503, 504].includes(status)
      ? `Cannot reach the API server (HTTP ${status})`
      : `Request failed (HTTP ${status})`
    const parts = [body.detail ?? fallback]
    if (body.missing_fields?.length) {
      parts.push(`missing: ${body.missing_fields.join(', ')}`)
    }
    if (body.invalid_fields?.length) {
      parts.push(body.invalid_fields.map((f) => `${f.field}: ${f.message}`).join('; '))
    }
    return parts.join(' — ')
  }
}

type TokenProvider = () => string | null
type UnauthorizedHandler = () => void

let getToken: TokenProvider = () => null
let onUnauthorized: UnauthorizedHandler = () => {}

/** Wired by the auth store: avoids a circular import between store and client. */
export function configureClient(options: {
  getToken: TokenProvider
  onUnauthorized: UnauthorizedHandler
}): void {
  getToken = options.getToken
  onUnauthorized = options.onUnauthorized
}

type Method = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'

export async function request<T>(
  method: Method,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  const response = await fetch(`${BASE_URL}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    // API key creation answers with a secret: never keep it in the HTTP cache.
    cache: 'no-store',
    signal,
  })

  if (!response.ok) {
    let errorBody: ApiErrorBody = {}
    try {
      errorBody = (await response.json()) as ApiErrorBody
    } catch {
      // Non-JSON error (e.g. proxy error page): keep the generic message.
    }
    // A 401 on an authenticated call means the session is gone (expired,
    // logged out elsewhere). Login failures are handled by the caller.
    const handled = response.status === 401 && token !== null
    if (handled) onUnauthorized()
    throw new ApiError(response.status, errorBody, handled)
  }

  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export const http = {
  get: <T>(path: string, signal?: AbortSignal) => request<T>('GET', path, undefined, signal),
  post: <T>(path: string, body?: unknown) => request<T>('POST', path, body),
  patch: <T>(path: string, body: unknown) => request<T>('PATCH', path, body),
  put: <T>(path: string, body: unknown) => request<T>('PUT', path, body),
  delete: (path: string) => request<void>('DELETE', path),
}

/** The File System Access API save dialog (Chromium only, not in the DOM typings). */
type SaveFilePicker = (options?: { suggestedName?: string }) => Promise<FileSystemFileHandle>

/** Delay before an object URL is released: the browser must have started the download. */
const REVOKE_DELAY_MS = 60_000

function filenameOf(response: Response, fallback: string): string {
  const disposition = response.headers.get('Content-Disposition') ?? ''
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition)
  if (!match?.[1]) return fallback
  try {
    return decodeURIComponent(match[1])
  } catch {
    return match[1]
  }
}

/**
 * GET a file with the bearer token and save it, named from Content-Disposition.
 *
 * Where the browser offers a save dialog (`showSaveFilePicker`), the body is
 * streamed straight into the chosen file, never held in memory: exports can be
 * large. Elsewhere it is buffered into a Blob and saved through a link.
 * Rejects with an `AbortError` DOMException when the user cancels the dialog
 * (see `isAbortError`).
 */
export async function downloadToFile(path: string, fallbackName: string): Promise<void> {
  const headers: Record<string, string> = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  const response = await fetch(`${BASE_URL}${path}`, { method: 'GET', headers, cache: 'no-store' })
  if (!response.ok) {
    let errorBody: ApiErrorBody = {}
    try {
      errorBody = (await response.json()) as ApiErrorBody
    } catch {
      // Non-JSON error: keep the generic message.
    }
    const handled = response.status === 401 && token !== null
    if (handled) onUnauthorized()
    throw new ApiError(response.status, errorBody, handled)
  }
  const filename = filenameOf(response, fallbackName)

  const picker = (window as Window & { showSaveFilePicker?: SaveFilePicker }).showSaveFilePicker
  if (typeof picker === 'function') {
    let handle: FileSystemFileHandle | null = null
    try {
      handle = await picker.call(window, { suggestedName: filename })
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') {
        // Cancelled by the user: stop the server from streaming on.
        await response.body?.cancel().catch(() => {})
        throw error
      }
      // Dialog refused (e.g. the click's user activation expired while the
      // response headers arrived): fall back to the Blob download below.
    }
    if (handle) {
      const writable = await handle.createWritable()
      if (response.body) await response.body.pipeTo(writable)
      else await writable.close()
      return
    }
  }

  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), REVOKE_DELAY_MS)
}
