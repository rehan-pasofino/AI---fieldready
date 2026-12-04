<script setup lang="ts">
import { computed } from 'vue'

import { ADMIN_NAV_ITEMS, NAV_ITEMS, SOP_GENERATOR_NAV, WCR_NAV } from '../../lib/nav'
import { useAuthStore } from '../../stores/auth'
import { useTasksStore } from '../../stores/tasks'
import AppLogo from '../ui/AppLogo.vue'
import PoweredBy from '../ui/PoweredBy.vue'

const auth = useAuthStore()
const tasks = useTasksStore()
const orgName = computed(() => auth.user?.org.name ?? '')
const orgLogo = computed(() => auth.user?.org.logo ?? null)
const assignedCount = computed(() => tasks.openAssignedCount)

const settingsNav = NAV_ITEMS.find((n) => n.to === '/settings')!
// Project managers get Client Reports in the MAIN list (they see no Admin group)
const mainNav = computed(() => {
  const items = NAV_ITEMS.filter((n) => n.to !== '/settings')
  return !auth.isAdmin && auth.canUseWcr ? [...items, WCR_NAV] : items
})
// Admin group: Team always; Client Reports / SOP Generator only when the org
// has each feature enabled
const adminNav = computed(() => [
  ...ADMIN_NAV_ITEMS,
  ...(auth.canUseWcr ? [WCR_NAV] : []),
  ...(auth.canUseSopGenerator ? [SOP_GENERATOR_NAV] : []),
])
</script>

<template>
  <aside class="sidebar" aria-label="Main navigation">
    <!-- low-opacity brand motif in the navy panel -->
    <img src="/brand/graphics/bg-motif.svg" alt="" class="sidebar-motif" aria-hidden="true" />

    <header class="sidebar-header">
      <AppLogo mark="orange" tone="light" :org="orgName" :src="orgLogo" :show-name="false" />
    </header>

    <nav class="sidebar-nav">
      <RouterLink
        v-for="item in mainNav"
        :key="item.to"
        :to="item.to"
        class="nav-item"
        active-class="nav-item--active"
      >
        <component :is="item.icon" class="nav-icon" aria-hidden="true" />
        <span class="nav-label">{{ item.label }}</span>
        <span v-if="item.to === '/tasks' && assignedCount" class="nav-badge">{{ assignedCount }}</span>
      </RouterLink>

      <template v-if="auth.isAdmin">
        <p class="nav-section-label label">Admin</p>
        <RouterLink
          v-for="item in adminNav"
          :key="item.to"
          :to="item.to"
          class="nav-item"
          active-class="nav-item--active"
        >
          <component :is="item.icon" class="nav-icon" aria-hidden="true" />
          <span class="nav-label">{{ item.label }}</span>
        </RouterLink>
      </template>
    </nav>

    <nav class="sidebar-footer" aria-label="Settings">
      <RouterLink :to="settingsNav.to" class="nav-item" active-class="nav-item--active">
        <component :is="settingsNav.icon" class="nav-icon" aria-hidden="true" />
        <span class="nav-label">{{ settingsNav.label }}</span>
      </RouterLink>
    </nav>

    <!-- Attribution — the sole AICG presence on client surfaces -->
    <div class="sidebar-credit">
      <PoweredBy tone="light" />
    </div>
  </aside>
</template>

<style scoped>
.sidebar {
  position: relative;
  display: flex;
  flex-direction: column;
  width: var(--sidebar-width);
  background: var(--navy-900);
  color: var(--text-on-navy);
  flex-shrink: 0;
  /* Sticky full-height (see AppLayout): short viewports scroll the nav
     internally instead of clipping it. */
  overflow-y: auto;
  overflow-x: hidden;
}

.sidebar-motif {
  position: absolute;
  bottom: -8%;
  right: -30%;
  width: 90%;
  opacity: 0.05;
  pointer-events: none;
}

.sidebar-header {
  position: relative;
  display: flex;
  justify-content: center; /* org logo (and monogram fallback) centered in the navy column */
  padding: var(--space-5) var(--space-4);
  border-bottom: 1px solid var(--navy-700);
}

.sidebar-nav {
  position: relative;
  display: flex;
  flex-direction: column;
  padding: var(--space-4) var(--space-3);
  gap: 2px;
  flex: 1;
}

.sidebar-footer {
  position: relative;
  padding: var(--space-3);
  border-top: 1px solid var(--navy-700);
}

.sidebar-credit {
  position: relative;
  padding: 0 var(--space-4) var(--space-4);
  text-align: center;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: 0 var(--space-3);
  height: var(--control-md);
  border-radius: var(--radius-md);
  color: var(--text-on-navy-muted);
  font-family: var(--font-ui);
  font-size: var(--fs-sm);
  font-weight: var(--fw-medium);
  transition: background var(--dur-fast) var(--ease-standard), color var(--dur-fast) var(--ease-standard);
}
.nav-item:hover {
  background: var(--navy-700);
  color: var(--text-on-navy);
}
.nav-item--active {
  background: rgba(231, 71, 21, 0.14);
  color: var(--white);
}
.nav-item--active .nav-icon {
  color: var(--orange-500);
  stroke-width: 2.4;
}

.nav-section-label {
  margin: var(--space-4) var(--space-3) var(--space-2);
  color: var(--text-on-navy-muted);
  opacity: 0.7;
}

.nav-icon {
  width: 20px;
  height: 20px;
  flex-shrink: 0;
}

.nav-label {
  flex: 1;
}

.nav-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  height: 20px;
  padding: 0 var(--space-1);
  border-radius: var(--radius-pill);
  background: var(--orange-500);
  color: var(--text-on-accent);
  font-size: var(--fs-3xs);
  font-weight: var(--fw-semibold);
}
</style>
