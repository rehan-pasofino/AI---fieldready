<script setup lang="ts">
import { computed, useSlots } from 'vue'
import { useRoute } from 'vue-router'

import PoweredBy from '../ui/PoweredBy.vue'
import AppBottomNav from './AppBottomNav.vue'
import AppSidebar from './AppSidebar.vue'
import AppTopbar from './AppTopbar.vue'

const route = useRoute()

// White-label attribution at the foot of every page — the sole AICG presence.
// The SOP chat is excluded: its layout is viewport-locked (the composer must
// sit on-screen without scrolling), so a footer would force scroll there.
const showCredit = computed(() => route.name !== 'sop')

// A view-provided fixed bottom bar (e.g. the meeting chat dock). When present,
// the content gets bottom clearance so the last card + credit scroll clear.
const slots = useSlots()
const hasDock = computed(() => !!slots.dock)
</script>

<template>
  <div class="app-layout">
    <a href="#main-content" class="visually-hidden skip-link">Skip to content</a>
    <!-- Dim navy logo watermark behind all content (non-interactive) -->
    <div class="app-watermark" aria-hidden="true">
      <img src="/brand/graphics/bg-motif-navy.svg" alt="" />
    </div>
    <!-- Desktop: persistent sidebar -->
    <AppSidebar class="app-sidebar" />

    <div class="app-main">
      <AppTopbar />
      <main
        id="main-content"
        class="app-content"
        :class="{ 'app-content--docked': hasDock }"
        tabindex="-1"
      >
        <div class="app-content-inner">
          <slot />
        </div>
        <div v-if="showCredit" class="app-credit">
          <PoweredBy />
        </div>
      </main>
      <!-- Mobile: view dock (if any) + bottom nav fused as ONE sticky unit, so
           the dock can never overlap the nav. Desktop: display:contents makes
           the wrapper layout-neutral (nav hidden, dock positions itself). -->
      <div class="app-bottom-stack">
        <slot name="dock" />
        <AppBottomNav class="app-bottomnav" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.app-layout {
  display: flex;
  min-height: 100vh;
}

/* Fixed navy logo watermark over the content region (right of the sidebar,
   below the topbar), behind the cards. Steady while content scrolls. */
.app-watermark {
  position: fixed;
  top: var(--topbar-height);
  left: var(--sidebar-width);
  right: 0;
  bottom: 0;
  z-index: -1;
  pointer-events: none;
  overflow: hidden;
}
.app-watermark img {
  position: absolute;
  right: -60px;
  bottom: -80px;
  width: 560px;
  opacity: 0.06;
}
@media (max-width: 1023px) {
  .app-watermark { left: 0; }
}

/* The sidebar stays pinned while the page scrolls (the topbar is already
   sticky) — Settings + the credit are always reachable on long pages. */
.app-sidebar {
  position: sticky;
  top: 0;
  height: 100dvh;
}

.app-main {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
}

/* Column flex so the credit can pin to the viewport bottom on short pages
   (margin-top: auto) while still trailing the content on long ones. */
.app-content {
  flex: 1;
  padding: var(--gutter-page);
  display: flex;
  flex-direction: column;
}

.app-content-inner {
  max-width: var(--content-max-width);
  width: 100%;
  margin: 0 auto;
}

.app-credit {
  display: flex;
  justify-content: center;
  padding: var(--space-6) 0 var(--space-2);
  margin-top: auto;
}

.app-bottomnav {
  display: none;
}

/* Desktop: the stack wrapper must not affect layout — the nav is hidden and
   a dock (position: fixed) places itself. */
.app-bottom-stack {
  display: contents;
}

/* Below lg: hide sidebar, show bottom nav; the stack pins dock + nav to the
   viewport bottom as one unit (the dock renders in-flow above the nav). */
@media (max-width: 1023px) {
  .app-sidebar {
    display: none;
  }
  .app-bottom-stack {
    display: block;
    position: sticky;
    bottom: 0;
    z-index: var(--z-sticky);
  }
  .app-bottomnav {
    display: flex;
  }
  .app-content {
    padding: var(--space-4);
  }
}

/* Desktop clearance for the fixed dock bar (≈84px bar + breathing room); on
   mobile the dock occupies real flow space inside the sticky stack, so no
   extra clearance is needed. Doubled class specificity so the padding
   shorthands above can't reset it. */
@media (min-width: 1024px) {
  .app-content.app-content--docked {
    padding-bottom: 104px;
  }
}
</style>
