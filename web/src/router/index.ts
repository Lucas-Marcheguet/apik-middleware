import {
  createRouter,
  createWebHistory,
  type RouteLocationNormalized,
  type RouteLocationGeneric,
  type RouteLocationRaw,
} from 'vue-router'

import AppLayout from '@/layouts/AppLayout.vue'
import { useAuthStore } from '@/stores/auth'

declare module 'vue-router' {
  interface RouteMeta {
    /** Needs a valid session (inherited by child routes). */
    requiresAuth?: boolean
    /** Login / signup: redirect to the app when already logged in. */
    guestOnly?: boolean
    title?: string
    /** No padding around the page: it fills the whole content area (Docs, Logs). */
    fullBleed?: boolean
  }
}

const numberParam = (route: RouteLocationNormalized, name: string) =>
  Number(route.params[name])

/** Legacy `?tab=` value of the old instance tabs -> new route name (`logs` goes to the global view). */
const LEGACY_TABS: Record<string, string> = {
  apps: 'instance-apps',
  models: 'instance-models',
  admins: 'instance-access',
  details: 'instance-settings',
}

function legacyInstanceTarget(to: RouteLocationNormalized | RouteLocationGeneric): RouteLocationRaw {
  const { tab, app, ...query } = to.query
  const instanceId = to.params.instanceId
  if (tab === 'logs') {
    return {
      name: 'logs',
      query: { instance: String(instanceId), ...(typeof app === 'string' ? { app } : {}) },
    }
  }
  const name = (typeof tab === 'string' && LEGACY_TABS[tab]) || 'instance-apps'
  return { name, params: { instanceId }, query }
}

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { guestOnly: true, title: 'Sign in' },
    },
    {
      path: '/login/sso',
      name: 'sso-callback',
      component: () => import('@/views/SsoCallbackView.vue'),
      meta: { guestOnly: true, title: 'Signing in' },
    },
    {
      path: '/signup',
      name: 'signup',
      component: () => import('@/views/SignupView.vue'),
      meta: { guestOnly: true, title: 'Create an account' },
    },
    {
      path: '/',
      component: AppLayout,
      meta: { requiresAuth: true },
      children: [
        { path: '', redirect: { name: 'instances' } },
        {
          path: 'instances',
          name: 'instances',
          component: () => import('@/views/InstancesView.vue'),
          meta: { title: 'Instances' },
        },
        {
          path: 'instances/:instanceId(\\d+)',
          name: 'instance',
          component: () => import('@/views/InstanceDetailView.vue'),
          props: (route) => ({ instanceId: numberParam(route, 'instanceId') }),
          meta: { title: 'Instance' },
          // Reached by name or by path alone (a child is not matched): lands on the
          // apps section, or on the section a legacy ?tab= link points to. A redirect
          // is evaluated on every navigation to this record, in-app ones included.
          redirect: (to) => legacyInstanceTarget(to),
          children: [
            {
              path: 'apps',
              name: 'instance-apps',
              component: () => import('@/views/instance/InstanceAppsView.vue'),
              meta: { title: 'Apps' },
            },
            {
              path: 'models',
              name: 'instance-models',
              component: () => import('@/views/instance/InstanceModelsView.vue'),
              meta: { title: 'Models' },
            },
            {
              // Admins only: the layout redirects a member once the instance is loaded.
              path: 'access',
              name: 'instance-access',
              component: () => import('@/views/instance/InstanceAccessView.vue'),
              meta: { title: 'Access' },
            },
            {
              path: 'settings',
              name: 'instance-settings',
              component: () => import('@/views/instance/InstanceSettingsView.vue'),
              meta: { title: 'Settings' },
            },
          ],
        },
        {
          path: 'instances/:instanceId(\\d+)/apps/:appId(\\d+)',
          name: 'app',
          component: () => import('@/views/AppDetailView.vue'),
          props: (route) => ({
            instanceId: numberParam(route, 'instanceId'),
            appId: numberParam(route, 'appId'),
          }),
          meta: { title: 'App' },
        },
        {
          path: 'logs',
          name: 'logs',
          component: () => import('@/views/LogsView.vue'),
          // Full height: the table and the docked detail panel scroll on their own.
          meta: { title: 'Logs', fullBleed: true },
        },
        {
          path: 'docs/api',
          name: 'api-docs',
          component: () => import('@/views/ApiDocsView.vue'),
          meta: { title: 'Docs', fullBleed: true },
        },
        {
          path: 'profile',
          name: 'profile',
          component: () => import('@/views/ProfileView.vue'),
          meta: { title: 'Profile' },
        },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  const authenticated = auth.hasValidSession()

  if (to.meta.requiresAuth) {
    if (!authenticated) {
      auth.clearSession()
      return { name: 'login', query: { redirect: to.fullPath } }
    }
    if (!auth.user) {
      try {
        await auth.fetchMe()
      } catch {
        auth.clearSession()
        return { name: 'login', query: { redirect: to.fullPath } }
      }
    }
  }

  if (to.meta.guestOnly && authenticated) return { name: 'instances' }
})

router.afterEach((to) => {
  document.title = to.meta.title ? `${to.meta.title} · apik-middleware` : 'apik-middleware'
})

export default router
