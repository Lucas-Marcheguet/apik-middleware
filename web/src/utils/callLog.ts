/**
 * Helpers shared by the Logs page (views/LogsView.vue, components/logs/): display
 * of a call, and the page's URL state.
 *
 * Plain functions with type-only imports: they run in the browser and in Node.
 */
import type { CallLog, LogFilters } from '@/api/types'

/** PrimeVue Tag severity of an HTTP status. */
export function statusSeverity(code: number): 'success' | 'warn' | 'danger' | 'secondary' {
  if (code < 300) return 'success'
  if (code >= 500) return 'danger'
  if (code >= 400) return 'warn'
  return 'secondary'
}

/**
 * Refused by the middleware before any attempt to reach Odoo. Other errors
 * (timeouts, unreachable instance, rejected credentials, misconfiguration,
 * internal errors) did contact or try to contact Odoo: their duration counts.
 */
const REFUSED_BEFORE_ODOO = new Set([
  'apik_middleware.InvalidApiKey',
  'apik_middleware.AppDisabled',
  'apik_middleware.AccessDenied',
  'apik_middleware.ValidationError',
  'apik_middleware.RequestTooLarge',
])

/** Duration of a call, or "—" when it was refused before reaching Odoo. */
export function durationLabel(log: CallLog): string {
  return log.error_name !== null && REFUSED_BEFORE_ODOO.has(log.error_name)
    ? '—'
    : `${log.duration_ms} ms`
}

// --------------------------------------------------------------- URL state

/**
 * The Logs page keeps every filter and the open entry in the route query:
 *
 * - `instance` (repeatable), `app`, `model`, `method`, `status` (`success` | `error`), `q`;
 * - `period` (`1h` | `24h` | `7d` | `30d`, default `24h`), or `from` and `to`
 *   (ISO 8601) for a custom range, which wins over `period`;
 * - `log`, the id of the open entry.
 */
export type LogPeriod = '1h' | '24h' | '7d' | '30d'
export type LogOutcome = 'success' | 'error'

export const LOG_PERIODS: { label: string; value: LogPeriod; hours: number }[] = [
  { label: 'Last hour', value: '1h', hours: 1 },
  { label: 'Last 24 hours', value: '24h', hours: 24 },
  { label: 'Last 7 days', value: '7d', hours: 24 * 7 },
  { label: 'Last 30 days', value: '30d', hours: 24 * 30 },
]

export const DEFAULT_LOG_PERIOD: LogPeriod = '24h'

/** A route query (vue-router's `LocationQuery`, written without importing it). */
export type RawQuery = Record<string, string | null | (string | null)[] | undefined>

/** What a patch sets: `null`, `''` or `[]` removes the key. */
export type QueryPatch = Record<string, string | string[] | null>

/** The filters of the Logs page, read from the route query (`log` excluded). */
export interface LogsQueryState {
  instanceIds: number[]
  appId: number | null
  model: string
  method: string
  status: LogOutcome | null
  q: string
  period: LogPeriod
  /** Custom range, as ISO strings; `from` set means a custom range. */
  from: string | null
  to: string | null
}

function values(raw: RawQuery[string]): string[] {
  if (raw === undefined || raw === null) return []
  return (Array.isArray(raw) ? raw : [raw]).filter((v): v is string => typeof v === 'string')
}

function first(raw: RawQuery[string]): string | null {
  return values(raw)[0] ?? null
}

/** A positive integer id, or null. */
function positiveId(raw: string | null): number | null {
  if (raw === null || !/^\d+$/.test(raw)) return null
  const id = Number(raw)
  return Number.isSafeInteger(id) && id > 0 ? id : null
}

function validDate(raw: string | null): string | null {
  return raw !== null && raw !== '' && !Number.isNaN(new Date(raw).getTime()) ? raw : null
}

export function parseLogsQuery(query: RawQuery): LogsQueryState {
  const instanceIds = [
    ...new Set(values(query.instance).map(positiveId).filter((id): id is number => id !== null)),
  ]
  const status = first(query.status)
  const period = first(query.period)
  const from = validDate(first(query.from))
  return {
    instanceIds,
    appId: positiveId(first(query.app)),
    model: first(query.model) ?? '',
    method: first(query.method) ?? '',
    status: status === 'success' || status === 'error' ? status : null,
    q: first(query.q) ?? '',
    period: LOG_PERIODS.some((p) => p.value === period) ? (period as LogPeriod) : DEFAULT_LOG_PERIOD,
    from,
    to: from === null ? null : validDate(first(query.to)),
  }
}

/** The open entry (`log`), or null. */
export function logIdFromQuery(query: RawQuery): number | null {
  return positiveId(first(query.log))
}

/**
 * API filters of a state. A period counts back from `now`, computed at fetch
 * time; a custom range without `to` ends now.
 */
export function apiFiltersOf(state: LogsQueryState, now = Date.now()): LogFilters {
  const filters: LogFilters = {}
  if (state.instanceIds.length) filters.instance_ids = [...state.instanceIds]
  if (state.appId !== null) filters.app_id = state.appId
  if (state.model.trim()) filters.model = state.model.trim()
  if (state.method.trim()) filters.method = state.method.trim()
  if (state.status !== null) filters.outcome = state.status
  if (state.q.trim()) filters.q = state.q.trim()
  if (state.from !== null) {
    filters.from = new Date(state.from).toISOString()
    filters.to = new Date(state.to ?? now).toISOString()
  } else {
    const hours = LOG_PERIODS.find((p) => p.value === state.period)?.hours ?? 24
    filters.from = new Date(now - hours * 3_600_000).toISOString()
    filters.to = new Date(now).toISOString()
  }
  return filters
}

/** An app seen in the loaded rows but unknown to the workspace (deleted: rows kept for admins). */
export interface LogsExtraApp {
  id: number
  name: string
  instanceId: number
}

/** A copy of `query` with `patch` applied. */
export function patchQuery(query: RawQuery, patch: QueryPatch): RawQuery {
  const next: RawQuery = { ...query }
  for (const [key, value] of Object.entries(patch)) {
    if (value === null || value === '' || (Array.isArray(value) && value.length === 0)) {
      delete next[key]
    } else {
      next[key] = value
    }
  }
  return next
}
