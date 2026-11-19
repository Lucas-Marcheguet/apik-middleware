import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import { appsApi, instancesApi } from '@/api/instances'
import type { App, Instance } from '@/api/types'

export interface InstanceApps {
  instance: Instance
  apps: App[]
}

const byName = <T extends { name: string }>(a: T, b: T) => a.name.localeCompare(b.name)

/**
 * Every app the user can reach, grouped by instance, for the sidebar quick access.
 * Two calls in parallel: the visible instances, and every visible app (GET /apps).
 * Pages call refresh() after they create, change or delete an instance, an app,
 * or a membership.
 */
export const useWorkspaceStore = defineStore('workspace', () => {
  const groups = ref<InstanceApps[]>([])
  const loaded = ref(false)
  const loading = ref(false)

  const instanceCount = computed(() => groups.value.length)
  const appCount = computed(() => groups.value.reduce((total, g) => total + g.apps.length, 0))

  /** Bumped by reset(): a load started before it must not write its result. */
  let generation = 0

  async function fetchOnce(): Promise<void> {
    const started = generation
    const [instances, apps] = await Promise.all([instancesApi.list(), appsApi.listAll()])
    if (started !== generation) return
    const appsByInstance = new Map<number, App[]>()
    for (const app of apps) {
      const list = appsByInstance.get(app.instance_id)
      if (list) list.push(app)
      else appsByInstance.set(app.instance_id, [app])
    }
    // Every visible instance gets a group, even with no visible app (sidebar count).
    groups.value = instances
      .map((instance) => ({
        instance,
        apps: (appsByInstance.get(instance.id) ?? []).sort(byName),
      }))
      .sort((a, b) => byName(a.instance, b.instance))
    loaded.value = true
  }

  let running: Promise<void> | null = null
  let again = false

  /** Reload; calls made during a load are merged into one more load at its end. */
  function refresh(): Promise<void> {
    if (running) {
      again = true
      return running
    }
    loading.value = true
    running = (async () => {
      try {
        do {
          again = false
          await fetchOnce()
        } while (again)
      } catch {
        // Secondary navigation: the pages report API errors themselves.
      } finally {
        loading.value = false
        running = null
      }
    })()
    return running
  }

  /** Forget everything (sign out, user change). */
  function reset(): void {
    generation += 1
    again = false
    groups.value = []
    loaded.value = false
  }

  return { groups, loaded, loading, instanceCount, appCount, refresh, reset }
})
