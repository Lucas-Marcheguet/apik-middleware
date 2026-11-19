/**
 * Types mirroring the apik-middleware Pydantic schemas (src/schemas/).
 * Datetimes are ISO 8601 strings, rendered by the API in APP_TIMEZONE.
 */

// ------------------------------------------------------------------- auth

export interface LoginRequest {
  username: string
  password: string
}

export interface LoginResponse {
  access_token: string
  token_type: string
  expires_at: string
}

export interface SsoProvider {
  id: string
  name: string
}

export interface AuthProviders {
  providers: SsoProvider[]
  password_login: boolean
  signup: boolean
}

export interface SignupRequest {
  username: string
  password: string
  email: string
}

export interface User {
  id: number
  username: string
  email: string
}

// -------------------------------------------------------------- instances

export type ApiType = 'xmlrpc' | 'json-2'

/** The caller's role on an instance (backend domain.access.Role). */
export type Role = 'admin' | 'member'

export const API_TYPES: ApiType[] = ['xmlrpc', 'json-2']

/** `api_key` is write-only: never returned by the API. */
export interface Instance {
  id: number
  name: string
  odoo_db: string
  url: string
  api_type: ApiType
  /** Admins manage the instance and all its apps; members only see their apps. */
  role: Role
  /** Odoo user for xmlrpc calls. Absent for members. */
  odoo_login?: string | null
  /** Last successful model sync (ISO datetime), null if never synced. */
  models_synced_at: string | null
  /** Reason of the last failed sync, null when the last sync succeeded. */
  models_sync_error: string | null
}

export interface InstanceCreate {
  name: string
  odoo_db: string
  url: string
  api_type: ApiType
  api_key: string
  /** Required by the API when `api_type` is xmlrpc. */
  odoo_login?: string
}

/** PATCH body: omitted fields are left unchanged, `null` is rejected. */
export type InstanceUpdate = Partial<InstanceCreate>

// ----------------------------------------------------------------- models

/** A model of the instance's catalogue (GET /instances/{id}/models). */
export interface CatalogueModel {
  id: number
  model: string
  name: string | null
  source: 'sync' | 'manual'
  is_available: boolean
  is_allowed: boolean
  /** Keys holding rights on the model: a number for admins, null for members. */
  key_count: number | null
}

export interface SyncResult {
  added: number
  updated: number
  unavailable: number
  total: number
  synced_at: string
}

// ------------------------------------------------------------------- apps

export interface App {
  id: number
  /** Public identifier used in the app's endpoint URL (/app/{uuid}/json/2/...). */
  uuid: string
  instance_id: number
  name: string
  is_active: boolean
  /** End of the 24 h debug window (ISO with offset); null when never enabled. */
  debug_until: string | null
}

export interface AppCreate {
  name: string
  is_active?: boolean
}

export type AppUpdate = Partial<AppCreate>

// ---------------------------------------------------------------- members

/** An instance admin or an app member (an existing account). */
export interface Member {
  id: number
  username: string
  email: string
}

// --------------------------------------------------------------- api keys

export interface ApiKey {
  id: number
  app_id: number
  /** First characters of the raw key, for display. */
  prefix: string
  created_at: string
  /** null = never expires. */
  expires_at: string | null
  /** null = not revoked. */
  revoked_at: string | null
}

export interface ApiKeyCreate {
  /** Timezone-aware ISO datetime, in the future. Omitted = never expires. */
  expires_at?: string
  /** Id of a key of the same app (revoked allowed) whose rights are copied. */
  copy_permissions_from?: number
}

export type Right = 'read' | 'create' | 'write' | 'unlink'

/** Rights of a key on one model; rows on non-allowed models are stored but inactive. */
export interface KeyPermission {
  model_id: number
  model: string
  is_available: boolean
  is_allowed: boolean
  rights: Right[]
}

/** Returned once, at creation: `key` cannot be retrieved later. */
export interface ApiKeyCreated extends ApiKey {
  key: string
}

// ------------------------------------------------------------------- logs

export interface CallLog {
  id: number
  created_at: string
  instance_id: number
  instance_name: string
  app_id: number
  api_key_id: number
  app_name: string
  key_prefix: string
  model: string
  method: string
  status: number
  duration_ms: number
  ids_count: number | null
  param_names: string[] | null
  request_bytes: number
  response_bytes: number
  error_name: string | null
  error_message: string | null
  has_payload: boolean
}

/** Bodies are only present for admins, when kept. */
export interface CallLogDetail extends CallLog {
  request_body: string | null
  response_body: string | null
  request_truncated: boolean | null
  response_truncated: boolean | null
}

export interface LogPage {
  items: CallLog[]
  next_cursor: string | null
  count: number
  count_capped: boolean
}

/**
 * Query filters of GET /logs and GET /logs/export; `from`/`to` are ISO 8601 with offset.
 * `instance_ids` is sent as a repeated `instance_id`; ids the user cannot see are ignored.
 */
export interface LogFilters {
  instance_ids?: number[]
  app_id?: number
  api_key_id?: number
  model?: string
  method?: string
  outcome?: 'success' | 'error'
  status?: number
  from?: string
  to?: string
  q?: string
}

/** One time bucket of GET /logs/stats; `start` is ISO 8601 with the APP_TIMEZONE offset. */
export interface LogStatsBucket {
  start: string
  success: number
  error: number
}

/** GET /logs/stats: same filters as the list, no cursor; ranges up to 31 days. */
export interface LogStats {
  count: number
  error_count: number
  p50_duration_ms: number | null
  bucket: 'hour' | 'day'
  buckets: LogStatsBucket[]
  top_errors: { error_name: string; count: number }[]
}

// ----------------------------------------------------------------- errors

/** Error bodies built by the exception handlers of src/main.py. */
export interface ApiErrorBody {
  detail?: string
  /** 409 only: the offending input field, when known. */
  field?: string | null
  /** 422 only. */
  missing_fields?: string[]
  /** 422 only. */
  invalid_fields?: { field: string; message: string }[]
}
