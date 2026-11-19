import { inject, type ComputedRef, type InjectionKey, type Ref } from 'vue'

import type { App, Instance } from '@/api/types'

/** What the instance layout shares with its section views (one fetch, in the layout). */
export interface InstanceContext {
  instanceId: ComputedRef<number>
  /** Loaded: the layout only renders the sections once it is set. */
  instance: Ref<Instance>
  apps: Ref<App[]>
  isAdmin: ComputedRef<boolean>
  /** Refresh the instance only (sync status). */
  reloadInstance: () => Promise<void>
  /** Refresh the instance and its apps (e.g. after losing the admin role). */
  reloadAll: () => Promise<void>
}

export const instanceContextKey: InjectionKey<InstanceContext> = Symbol('instanceContext')

export function useInstanceContext(): InstanceContext {
  const context = inject(instanceContextKey)
  if (!context) throw new Error('useInstanceContext() must be used inside InstanceDetailView')
  return context
}
