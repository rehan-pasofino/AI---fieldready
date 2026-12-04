<script setup lang="ts">
import { computed } from 'vue'

import { NAV_ITEMS, SOP_GENERATOR_NAV, WCR_NAV } from '../../lib/nav'
import { useAuthStore } from '../../stores/auth'

const auth = useAuthStore()
// Feature tabs (Reports for WCR orgs, Generate for SOP-generator orgs) slot in
// before Settings — Settings always stays the LAST tab.
const items = computed(() => {
  const features = [
    ...(auth.canUseWcr ? [WCR_NAV] : []),
    ...(auth.canUseSopGenerator ? [SOP_GENERATOR_NAV] : []),
  ]
  if (features.length === 0) return NAV_ITEMS
  const settingsIdx = NAV_ITEMS.findIndex((n) => n.to === '/settings')
  return [
    ...NAV_ITEMS.slice(0, settingsIdx),
    ...features,
    ...NAV_ITEMS.slice(settingsIdx),
  ]
})
</script>

<template>
  <nav class="bottom-nav" aria-label="Main navigation">
    <RouterLink
      v-for="item in items"
      :key="item.to"
      :to="item.to"
      class="tab"
      active-class="tab--active"
    >
      <component :is="item.icon" class="tab-icon" aria-hidden="true" />
      <span class="tab-label">{{ item.short }}</span>
    </RouterLink>
  </nav>
</template>

<style scoped>
.bottom-nav {
  display: flex;
  gap: 2px;
  /* Height is tied to the token other fixed elements offset by (dock, toasts) */
  min-height: calc(var(--bottomnav-height) + env(safe-area-inset-bottom, 0px));
  padding: var(--space-2) var(--space-2) calc(var(--space-2) + env(safe-area-inset-bottom, 0px));
  background: var(--white);
  border-top: 1px solid var(--border-subtle);
}

.tab {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: var(--space-2) 0;
  min-height: 44px;
  color: var(--neutral-500);
  font-family: var(--font-ui);
  font-size: var(--fs-3xs);
  font-weight: var(--fw-medium);
}

.tab-icon {
  width: 22px;
  height: 22px;
  color: var(--neutral-400);
  transition: color var(--dur-fast) var(--ease-standard);
}

.tab--active {
  color: var(--orange-600);
  font-weight: var(--fw-semibold);
}
.tab--active .tab-icon {
  color: var(--orange-500);
  stroke-width: 2.4;
}
</style>
