import { ApiError } from '@/api/client'
import { notify } from '@/utils/feedback'

/** Show an API (or network) error to the user. */
export function notifyError(error: unknown, fallback = 'Unexpected error'): void {
  // Expired session: the client already redirected to the login page.
  if (error instanceof ApiError && error.handled) return
  let message = fallback
  if (error instanceof ApiError) message = error.message
  else if (error instanceof TypeError) message = 'Cannot reach the API server'
  else if (error instanceof Error) message = error.message
  notify.error(message)
}

/** True when the user cancelled an operation (e.g. closed a save dialog): not an error to show. */
export function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}
