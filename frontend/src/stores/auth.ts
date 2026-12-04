import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

export interface SessionOrg {
  id: string
  name: string
  slug: string
  /** white-label: the org's own logo URL (uploaded or external), or null */
  logo: string | null
  /** Weekly Client Report generator — per-org opt-in (admin-only feature) */
  wcr_enabled: boolean
  /** SOP generator (transcript → SOP doc) — per-org opt-in, admin-only */
  sop_generator_enabled: boolean
}

export interface SessionUser {
  id: string
  email: string
  name: string
  role: 'superadmin' | 'admin' | 'project_manager' | 'member'
  org: SessionOrg
}

/** Session state, hydrated from GET /api/auth/me (httpOnly cookie carries auth). */
export const useAuthStore = defineStore('auth', () => {
  const user = ref<SessionUser | null>(null)
  const loaded = ref(false)

  const isAuthenticated = computed(() => user.value !== null)
  const isAdmin = computed(
    () => user.value?.role === 'admin' || user.value?.role === 'superadmin',
  )
  const isSuperadmin = computed(() => user.value?.role === 'superadmin')
  const isProjectManager = computed(() => user.value?.role === 'project_manager')
  /** WCR: admins (all projects) + project managers (their own), on opted-in orgs. */
  const canUseWcr = computed(
    () =>
      (isAdmin.value || isProjectManager.value) &&
      user.value?.org.wcr_enabled === true,
  )
  /** SOP generator: admins only (no PM), on opted-in orgs. */
  const canUseSopGenerator = computed(
    () => isAdmin.value && user.value?.org.sop_generator_enabled === true,
  )

  async function fetchSession(): Promise<void> {
    try {
      const response = await fetch('/api/auth/me', { credentials: 'include' })
      if (response.ok) {
        const body = await response.json()
        user.value = body.data as SessionUser
      } else {
        user.value = null
      }
    } catch {
      user.value = null
    } finally {
      loaded.value = true
    }
  }

  async function logout(): Promise<void> {
    await fetch('/api/auth/logout', { method: 'POST', credentials: 'include' })
    user.value = null
    window.location.assign('/login')
  }

  return { user, loaded, isAuthenticated, isAdmin, isSuperadmin, isProjectManager, canUseWcr, canUseSopGenerator, fetchSession, logout }
})
