<script setup lang="ts">
import { Bell } from 'lucide-vue-next'
import { computed } from 'vue'
import type { ComponentPublicInstance } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { useDismissable } from '../../composables/useDismissable'
import { relativeTime } from '../../lib/time'
import { useNotificationsStore } from '../../stores/notifications'
import { useUiStore } from '../../stores/ui'
import IconButton from '../ui/IconButton.vue'
import Tooltip from '../ui/Tooltip.vue'
import UserMenu from './UserMenu.vue'

const notifications = useNotificationsStore()
const ui = useUiStore()
const route = useRoute()
const router = useRouter()  // notification links navigate on click

// Show the current page's name in the topbar. A view may override with a dynamic
// title (e.g. the meeting name); otherwise fall back to the route's meta.title.
const pageTitle = computed(() => ui.titleOverride || String(route.meta.title ?? ''))

const notifLabel = computed(
  () => `Notifications${notifications.hasUnread ? ` (${notifications.unreadCount} unread)` : ''}`,
)

// Notification panel + user menu — both use the shared disclosure foundation.
// The bell keeps id 'notif-panel' (asserted by E2E). Function refs bind the
// trigger DOM node (IconButton exposes it via $el) and the panel element.
const bell = useDismissable({
  id: 'notif-panel',
  onOpen: () => notifications.fetchAll(),
  initialFocus: () =>
    document.getElementById('notif-panel')?.querySelector<HTMLElement>('.notif-item, .notif-mark-all'),
})

function setBellTrigger(instance: Element | ComponentPublicInstance | null) {
  const node = (instance as ComponentPublicInstance | null)?.$el
  bell.triggerRef.value = node instanceof HTMLElement ? node : null
}
function setBellPanel(el: Element | ComponentPublicInstance | null) {
  bell.contentRef.value = el instanceof HTMLElement ? el : null
}

function onNotificationClick(id: string, link: string | null) {
  notifications.markRead(id)
  bell.close()
  if (link) router.push(link)
}
</script>

<template>
  <header class="topbar">
    <!-- The current page's name leads the bar. No org mark here — on mobile the
         org identity lives in the app icon / tab title / user menu; on desktop
         it lives in the sidebar. -->
    <h1 class="topbar-title">{{ pageTitle }}</h1>

    <div class="topbar-actions">
      <div class="notif-wrap">
        <Tooltip label="Notifications" side="bottom">
          <IconButton
            :ref="setBellTrigger"
            class="icon-button"
            :label="notifLabel"
            :show-title="false"
            v-bind="bell.triggerAttrs.value"
            @click="bell.toggle"
          >
            <Bell aria-hidden="true" />
            <span v-if="notifications.hasUnread" class="notif-badge">
              {{ notifications.unreadCount > 9 ? '9+' : notifications.unreadCount }}
            </span>
          </IconButton>
        </Tooltip>

        <div
          v-if="bell.isOpen.value"
          :id="bell.contentId"
          :ref="setBellPanel"
          class="notif-panel"
          tabindex="-1"
          aria-label="Notifications"
        >
          <header class="notif-head">
            <span class="notif-title">Notifications</span>
            <button
              v-if="notifications.hasUnread"
              class="notif-mark-all"
              @click="notifications.markAllRead()"
            >
              Mark all read
            </button>
          </header>
          <ul v-if="notifications.items.length" class="notif-list">
            <li v-for="n in notifications.items" :key="n.id">
              <button
                class="notif-item"
                :class="{ 'notif-item--unread': !n.is_read }"
                @click="onNotificationClick(n.id, n.link)"
              >
                <span class="notif-dot" :class="{ 'notif-dot--on': !n.is_read }" aria-hidden="true" />
                <span class="notif-body">
                  <span class="notif-message">{{ n.message }}</span>
                  <span class="notif-time">{{ relativeTime(n.created_at) }}</span>
                </span>
              </button>
            </li>
          </ul>
          <p v-else class="notif-empty">You're all caught up.</p>
        </div>
      </div>

      <UserMenu />
    </div>
  </header>
</template>

<style scoped>
.topbar {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  height: var(--topbar-height);
  /* Reserve the iOS status-bar inset up top so the title clears the system clock;
     content box stays 60px (border-box + --topbar-height includes the inset). */
  padding: env(safe-area-inset-top, 0px) var(--space-6) 0;
  background: var(--surface-card);
  border-bottom: 1px solid var(--border-subtle);
  flex-shrink: 0;
  /* Pin to the top so content scrolls under the opaque bar (incl. the status-bar
     inset region) instead of smearing behind the translucent iOS status bar. */
  position: sticky;
  top: 0;
  z-index: var(--z-sticky);
}

.topbar-title {
  font-family: var(--font-display);
  font-weight: var(--fw-semibold);
  font-size: var(--fs-xl);
  color: var(--text-strong);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  /* Must be allowed to shrink or a long dynamic title (meeting names) pushes
     the actions off-screen — the ellipsis above only works with min-width: 0. */
  min-width: 0;
  margin: 0;
}

.topbar-actions {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin-left: auto;
}

/* Notifications — the bell itself is an <IconButton> (self-styled). */
.notif-wrap {
  position: relative;
  display: inline-flex;
}
.notif-badge {
  position: absolute;
  top: 2px;
  right: 2px;
  min-width: 16px;
  height: 16px;
  padding: 0 4px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-pill);
  background: var(--orange-500);
  color: var(--text-on-accent);
  font-size: var(--fs-3xs);
  font-weight: var(--fw-bold);
  line-height: 1;
}
.notif-panel {
  position: absolute;
  top: calc(100% + var(--space-2));
  right: 0;
  width: 340px;
  max-width: calc(100vw - var(--space-8));
  max-height: 60vh;
  overflow-y: auto;
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-lg);
  z-index: var(--z-dropdown);
}
.notif-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
}
.notif-title { font-family: var(--font-display); font-weight: var(--fw-semibold); color: var(--text-strong); }
.notif-mark-all {
  border: none;
  background: transparent;
  color: var(--orange-600);
  font-size: var(--fs-sm);
  font-weight: var(--fw-medium);
  cursor: pointer;
}
.notif-mark-all:hover { text-decoration: underline; }
.notif-list { list-style: none; margin: 0; padding: var(--space-1); display: flex; flex-direction: column; }
.notif-item {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  width: 100%;
  text-align: left;
  padding: var(--space-3);
  border: none;
  border-radius: var(--radius-md);
  background: transparent;
  cursor: pointer;
  transition: background var(--dur-fast) var(--ease-standard);
}
.notif-item:hover { background: var(--surface-sunken); }
.notif-item--unread { background: var(--orange-050); }
.notif-item--unread:hover { background: var(--orange-100); }
.notif-dot {
  width: 8px;
  height: 8px;
  margin-top: 5px;
  border-radius: 50%;
  background: transparent;
  flex-shrink: 0;
}
.notif-dot--on { background: var(--orange-500); }
.notif-body { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.notif-message { font-size: var(--fs-sm); color: var(--text-strong); }
.notif-time { font-size: var(--fs-2xs); color: var(--text-muted); }
.notif-empty { padding: var(--space-6); text-align: center; color: var(--text-muted); font: var(--text-body-sm); }

/* Mobile: hide the wide search; the page title still leads the bar */
@media (max-width: 1023px) {
  .topbar {
    gap: var(--space-2);
    /* Keep the top inset here too — this override would otherwise zero it out on
       exactly the phones that have the notch. */
    padding: env(safe-area-inset-top, 0px) var(--space-4) 0;
  }
  .topbar-search {
    display: none;
  }
  /* Anchor the panel to the viewport, not the bell, so it can't run off-screen */
  .notif-panel {
    position: fixed;
    top: calc(var(--topbar-height) + var(--space-1));
    left: var(--space-3);
    right: var(--space-3);
    width: auto;
    max-width: none;
    max-height: 70vh;
  }
}
</style>
