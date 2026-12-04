import { createRouter, createWebHistory } from 'vue-router'

import { useAuthStore } from '../stores/auth'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  // Without this, SPA navigations keep the previous page's scroll offset — on
  // iOS the new (often shorter) page appears yanked upward and stays there.
  // Back/forward restores the saved position; normal navigation starts at top.
  scrollBehavior(_to, _from, savedPosition) {
    return savedPosition ?? { top: 0 }
  },
  routes: [
    { path: '/', redirect: '/dashboard' },
    {
      path: '/login',
      name: 'login',
      component: () => import('../views/LoginView.vue'),
      meta: { title: 'Sign in' },
    },
    {
      path: '/task/:token',
      name: 'task-confirm',
      component: () => import('../views/TaskConfirmView.vue'),
      meta: { title: 'Task', public: true },
    },
    {
      path: '/invite/:token',
      name: 'invite',
      component: () => import('../views/InviteView.vue'),
      meta: { title: 'Accept invitation', public: true },
    },
    {
      path: '/superadmin',
      name: 'superadmin',
      component: () => import('../views/SuperadminView.vue'),
      meta: { title: 'Platform admin', requiresAuth: true, requiresSuperadmin: true },
    },
    {
      path: '/dashboard',
      name: 'dashboard',
      component: () => import('../views/DashboardView.vue'),
      meta: { title: 'Dashboard', requiresAuth: true },
    },
    {
      path: '/meetings/:id',
      name: 'meeting-detail',
      component: () => import('../views/MeetingDetailView.vue'),
      meta: { title: 'Meeting', requiresAuth: true },
    },
    {
      path: '/tasks',
      name: 'tasks',
      component: () => import('../views/TasksView.vue'),
      meta: { title: 'Tasks assigned', requiresAuth: true },
    },
    // Pre-2.0 name for the tasks page — old links and installs keep working
    { path: '/assigned', redirect: '/tasks' },
    {
      path: '/ask',
      name: 'ask-meetings',
      component: () => import('../views/AskMeetingsView.vue'),
      meta: { title: 'Ask your meetings', requiresAuth: true },
    },
    {
      path: '/sop',
      name: 'sop',
      component: () => import('../views/SopAssistantView.vue'),
      meta: { title: 'SOP Assistant', requiresAuth: true },
    },
    {
      path: '/settings',
      name: 'settings',
      component: () => import('../views/SettingsView.vue'),
      meta: { title: 'Settings', requiresAuth: true },
    },
    {
      path: '/admin/team',
      name: 'admin-team',
      component: () => import('../views/AdminTeamView.vue'),
      meta: { title: 'Team', requiresAuth: true, requiresAdmin: true },
    },
    {
      path: '/integrations',
      name: 'integrations',
      component: () => import('../views/IntegrationsView.vue'),
      // All users: everyone manages their own Fireflies; the Read.ai section
      // inside is admin-only (gated in the view).
      meta: { title: 'Integrations', requiresAuth: true },
    },
    // Old admin-only path — keep existing links/bookmarks working
    { path: '/admin/integrations', redirect: '/integrations' },
    {
      path: '/documents',
      name: 'documents',
      component: () => import('../views/DocumentsView.vue'),
      meta: { title: 'Documents', requiresAuth: true },
    },
    // The docs page used to be admin-only here — keep old links working
    { path: '/admin/docs', redirect: '/documents' },
    {
      path: '/reports',
      name: 'wcr-projects',
      component: () => import('../views/WcrProjectsView.vue'),
      meta: { title: 'Client Reports', requiresAuth: true, requiresWcr: true },
    },
    {
      path: '/reports/:projectId',
      name: 'wcr-report',
      component: () => import('../views/WcrReportView.vue'),
      meta: { title: 'Weekly Report', requiresAuth: true, requiresWcr: true },
    },
    {
      path: '/sop-generator',
      name: 'sop-generator',
      component: () => import('../views/SopGeneratorView.vue'),
      meta: { title: 'SOP Generator', requiresAuth: true, requiresSopGenerator: true },
    },
    {
      path: '/admin/branding',
      name: 'admin-branding',
      component: () => import('../views/AdminBrandingView.vue'),
      // Superadmin-only for now — org admins manage team + SOP docs only
      meta: { title: 'Branding', requiresAuth: true, requiresSuperadmin: true },
    },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  // Public routes (invite landing) never need a session
  if (to.meta.public) {
    return true
  }
  if (!auth.loaded) {
    await auth.fetchSession()
  }
  if (to.meta.requiresAuth && !auth.isAuthenticated) {
    return { name: 'login' }
  }
  if (to.meta.requiresSuperadmin && auth.user?.role !== 'superadmin') {
    return { name: 'dashboard' }
  }
  if (
    to.meta.requiresAdmin &&
    auth.user?.role !== 'admin' &&
    auth.user?.role !== 'superadmin'
  ) {
    return { name: 'dashboard' }
  }
  // WCR: role gate (admin or project manager) + the per-org opt-in, together
  if (to.meta.requiresWcr && !auth.canUseWcr) {
    return { name: 'dashboard' }
  }
  // SOP generator: admin role + the per-org opt-in, together
  if (to.meta.requiresSopGenerator && !auth.canUseSopGenerator) {
    return { name: 'dashboard' }
  }
  if (to.name === 'login' && auth.isAuthenticated) {
    return { name: 'dashboard' }
  }
  return true
})

export default router
