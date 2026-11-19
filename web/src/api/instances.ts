/** Endpoints of src/routes/users/instances.py (prefix /instances). */
import { downloadToFile, http } from './client'
import type {
  ApiKey,
  ApiKeyCreate,
  ApiKeyCreated,
  App,
  CallLogDetail,
  CatalogueModel,
  LogFilters,
  LogPage,
  LogStats,
  AppCreate,
  AppUpdate,
  Instance,
  InstanceCreate,
  InstanceUpdate,
  KeyPermission,
  Member,
  Right,
  SyncResult,
} from './types'

export const instancesApi = {
  list: () => http.get<Instance[]>('/instances'),
  get: (id: number) => http.get<Instance>(`/instances/${id}`),
  create: (body: InstanceCreate) => http.post<Instance>('/instances', body),
  update: (id: number, body: InstanceUpdate) => http.patch<Instance>(`/instances/${id}`, body),
  /** 409 if the instance still has apps. */
  remove: (id: number) => http.delete(`/instances/${id}`),
}

export const appsApi = {
  /** Every app the user can see, across instances (GET /apps): by instance, then name. */
  listAll: () => http.get<App[]>('/apps'),
  /** Admins get every app of the instance, members only their own. */
  list: (instanceId: number) => http.get<App[]>(`/instances/${instanceId}/apps`),
  get: (instanceId: number, appId: number) =>
    http.get<App>(`/instances/${instanceId}/apps/${appId}`),
  create: (instanceId: number, body: AppCreate) =>
    http.post<App>(`/instances/${instanceId}/apps`, body),
  update: (instanceId: number, appId: number, body: AppUpdate) =>
    http.patch<App>(`/instances/${instanceId}/apps/${appId}`, body),
  /** Admin only (403 for members): opens or closes the 24 h debug window. */
  setDebug: (instanceId: number, appId: number, enabled: boolean) =>
    http.put<App>(`/instances/${instanceId}/apps/${appId}/debug`, { enabled }),
  /** The app's API keys are deleted with it. */
  remove: (instanceId: number, appId: number) =>
    http.delete(`/instances/${instanceId}/apps/${appId}`),
}

/**
 * Endpoints of src/routes/users/members.py. Admin-only (403 for members).
 * `user` is a username or an email; the username is tried first.
 */
export const membersApi = {
  listAdmins: (instanceId: number) => http.get<Member[]>(`/instances/${instanceId}/admins`),
  /** 404 unknown user, 409 already an admin. */
  addAdmin: (instanceId: number, user: string) =>
    http.post<Member>(`/instances/${instanceId}/admins`, { user }),
  /** 409 when removing the last admin. */
  removeAdmin: (instanceId: number, userId: number) =>
    http.delete(`/instances/${instanceId}/admins/${userId}`),
  listAppMembers: (instanceId: number, appId: number) =>
    http.get<Member[]>(`/instances/${instanceId}/apps/${appId}/members`),
  /** 404 unknown user, 409 already a member. */
  addAppMember: (instanceId: number, appId: number, user: string) =>
    http.post<Member>(`/instances/${instanceId}/apps/${appId}/members`, { user }),
  removeAppMember: (instanceId: number, appId: number, userId: number) =>
    http.delete(`/instances/${instanceId}/apps/${appId}/members/${userId}`),
}

export const apiKeysApi = {
  list: (instanceId: number, appId: number) =>
    http.get<ApiKey[]>(`/instances/${instanceId}/apps/${appId}/api-keys`),
  create: (instanceId: number, appId: number, body: ApiKeyCreate) =>
    http.post<ApiKeyCreated>(`/instances/${instanceId}/apps/${appId}/api-keys`, body),
  /** Revocation, not deletion: the key stays listed with its revoked_at date. */
  revoke: (instanceId: number, appId: number, keyId: number) =>
    http.delete(`/instances/${instanceId}/apps/${appId}/api-keys/${keyId}`),
}

/** Model catalogue of an instance. Reads: any role; writes: admins only. */
export const modelsApi = {
  list: (instanceId: number) => http.get<CatalogueModel[]>(`/instances/${instanceId}/models`),
  /** 502/504 when Odoo fails: the body carries `detail`. */
  sync: (instanceId: number) =>
    http.post<SyncResult>(`/instances/${instanceId}/models/sync`),
  /** 409 on a duplicate (field "model"), 422 on a bad technical name. */
  add: (instanceId: number, body: { model: string; name?: string }) =>
    http.post<CatalogueModel>(`/instances/${instanceId}/models`, body),
  /** 409 for a synchronised model. */
  remove: (instanceId: number, modelId: number) =>
    http.delete(`/instances/${instanceId}/models/${modelId}`),
  /** Admin only. 422 when an id belongs to another instance. */
  setAllowed: (instanceId: number, modelIds: number[], allowed: boolean) =>
    http.patch<{ updated: number }>(`/instances/${instanceId}/models/allowed`, {
      model_ids: modelIds,
      allowed,
    }),
}

/** Per-key rights on models. Admins and app members. */
export const permissionsApi = {
  get: (instanceId: number, appId: number, keyId: number) =>
    http.get<KeyPermission[]>(
      `/instances/${instanceId}/apps/${appId}/api-keys/${keyId}/permissions`,
    ),
  /** Replaces the rights on allowed models. 422: non-allowed/foreign/duplicate model; 409: revoked key. */
  replace: (
    instanceId: number,
    appId: number,
    keyId: number,
    rows: { model_id: number; rights: Right[] }[],
  ) =>
    http.put<KeyPermission[]>(
      `/instances/${instanceId}/apps/${appId}/api-keys/${keyId}/permissions`,
      rows,
    ),
}

function logQuery(filters: LogFilters, cursor?: string | null): string {
  const params = new URLSearchParams()
  const { instance_ids: instanceIds, ...rest } = filters
  for (const id of instanceIds ?? []) params.append('instance_id', String(id))
  for (const [key, value] of Object.entries(rest)) {
    if (value !== undefined && value !== null && value !== '') params.set(key, String(value))
  }
  if (cursor) params.set('cursor', cursor)
  const text = params.toString()
  return text ? `?${text}` : ''
}

/**
 * Calls recorded by the gateway, across every visible instance
 * (src/routes/users/logs.py, prefix /logs). Newest first.
 */
export const logsApi = {
  list: (filters: LogFilters, cursor?: string | null) =>
    http.get<LogPage>(`/logs${logQuery(filters, cursor)}`),
  /** KPIs, buckets and top errors of the filtered entries (no cursor). 422 above 31 days. */
  stats: (filters: LogFilters, signal?: AbortSignal) =>
    http.get<LogStats>(`/logs/stats${logQuery(filters)}`, signal),
  /** Bodies only for admins of the entry's instance, when kept. 404 when not visible. */
  get: (logId: number) => http.get<CallLogDetail>(`/logs/${logId}`),
  /**
   * Saves the CSV of the filtered entries (no cursor), streamed to disk where
   * the browser allows it. Rejects with an AbortError when the user cancels
   * the save dialog.
   */
  export: (filters: LogFilters): Promise<void> =>
    downloadToFile(`/logs/export${logQuery(filters)}`, 'logs.csv'),
}

/** Endpoints of src/routes/users/api_docs.py (prefix /api-docs). */
export const docsApi = {
  /** OpenAPI 3.1 document of the apps' endpoint POST /app/{app_uuid}/json/2/{model}/{method}. */
  json2Reference: () => http.get<Record<string, unknown>>('/api-docs/json-2'),
}
