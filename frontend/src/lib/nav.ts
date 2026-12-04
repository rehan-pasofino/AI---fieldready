import {
  ClipboardCheck,
  FileChartColumn,
  FilePenLine,
  FileStack,
  LayoutDashboard,
  MessageSquare,
  Plug,
  Settings,
  Users,
} from 'lucide-vue-next'
import type { Component } from 'vue'

export interface NavItem {
  to: string
  label: string
  /** short label for the mobile bottom nav */
  short: string
  icon: Component
}

/** Primary navigation, shared by the desktop sidebar and mobile bottom nav. */
export const NAV_ITEMS: NavItem[] = [
  { to: '/dashboard', label: 'Dashboard', short: 'Home', icon: LayoutDashboard },
  { to: '/tasks', label: 'Tasks', short: 'Tasks', icon: ClipboardCheck },
  { to: '/sop', label: 'SOP Assistant', short: 'SOP', icon: MessageSquare },
  { to: '/documents', label: 'Documents', short: 'Docs', icon: FileStack },
  { to: '/settings', label: 'Settings', short: 'Settings', icon: Settings },
]

/** Org-admin navigation — shown only to admin/superadmin roles.
 * Branding is deliberately absent (superadmin-only for now, route kept gated).
 * SOP documents moved to the shared /documents page (2026-08-03) — admins get
 * upload/delete controls there; this group is just Team now. */
export const ADMIN_NAV_ITEMS: NavItem[] = [
  { to: '/admin/team', label: 'Team', short: 'Team', icon: Users },
]

/** WCR — Weekly Client Report generator. Admin-only AND per-org opt-in
 * (auth.canUseWcr); rendered conditionally by the sidebar admin group and
 * appended as a mobile bottom-nav tab when available. */
export const WCR_NAV: NavItem = {
  to: '/reports',
  label: 'Client Reports',
  short: 'Reports',
  icon: FileChartColumn,
}

/** SOP Generator — transcript → styled SOP Word doc. Admin-only AND per-org
 * opt-in (auth.canUseSopGenerator); rendered conditionally like WCR. */
export const SOP_GENERATOR_NAV: NavItem = {
  to: '/sop-generator',
  label: 'SOP Generator',
  short: 'Generate',
  icon: FilePenLine,
}

/** Integrations is a per-user page (everyone connects their own Fireflies; the
 * Read.ai section inside is admin-only) — reached from Settings, not the admin
 * group, and not in the space-limited mobile bottom nav. */
export const INTEGRATIONS_NAV: NavItem = {
  to: '/integrations',
  label: 'Integrations',
  short: 'Integrations',
  icon: Plug,
}
