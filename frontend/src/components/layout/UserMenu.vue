<script setup lang="ts">
import type { ComponentPublicInstance } from 'vue'
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowLeft, LogOut, ShieldCheck } from 'lucide-vue-next'

import { useDismissable } from '../../composables/useDismissable'
import { useAuthStore } from '../../stores/auth'
import PoweredBy from '../ui/PoweredBy.vue'
import UserAvatar from '../ui/UserAvatar.vue'

// Shared avatar dropdown used by both the app topbar and the standalone Platform
// admin header, so the account menu is identical everywhere. Context-aware: it
// offers "Platform admin" on the app and "Back to app" while on the admin page.
const auth = useAuthStore()
const route = useRoute()
const userName = computed(() => auth.user?.name ?? '')
const isOnSuperadmin = computed(() => route.name === 'superadmin')

const menu = useDismissable({
  id: 'user-menu',
  initialFocus: () => document.getElementById('user-menu')?.querySelector<HTMLElement>('.user-menu-item'),
})
function setMenuTrigger(el: Element | ComponentPublicInstance | null) {
  menu.triggerRef.value = el instanceof HTMLElement ? el : null
}
function setMenuPanel(el: Element | ComponentPublicInstance | null) {
  menu.contentRef.value = el instanceof HTMLElement ? el : null
}
</script>

<template>
  <div class="user-menu-wrap">
    <button
      :ref="setMenuTrigger"
      class="user-trigger"
      :aria-label="`Account menu for ${userName}`"
      v-bind="menu.triggerAttrs.value"
      @click="menu.toggle"
    >
      <UserAvatar :name="userName" />
    </button>

    <div
      v-if="menu.isOpen.value"
      :id="menu.contentId"
      :ref="setMenuPanel"
      class="user-menu"
      tabindex="-1"
      aria-label="Account"
    >
      <div class="user-menu-head">
        <span class="user-menu-name">{{ userName }}</span>
        <span v-if="auth.user?.email" class="user-menu-email">{{ auth.user.email }}</span>
        <span v-if="auth.user?.org?.name" class="user-menu-org">{{ auth.user.org.name }}</span>
      </div>
      <RouterLink
        v-if="isOnSuperadmin"
        :to="{ name: 'dashboard' }"
        class="user-menu-item"
        @click="menu.close()"
      >
        <ArrowLeft aria-hidden="true" />
        Back to app
      </RouterLink>
      <RouterLink
        v-else-if="auth.isSuperadmin"
        :to="{ name: 'superadmin' }"
        class="user-menu-item"
        @click="menu.close()"
      >
        <ShieldCheck aria-hidden="true" />
        Platform admin
      </RouterLink>
      <button class="user-menu-item" @click="auth.logout()">
        <LogOut aria-hidden="true" />
        Sign out
      </button>
      <div class="user-menu-credit">
        <PoweredBy />
      </div>
    </div>
  </div>
</template>

<style scoped>
/* Mirrors the notification panel disclosure */
.user-menu-wrap { position: relative; display: inline-flex; }
.user-trigger {
  display: inline-flex;
  align-items: center;
  padding: 0;
  border: none;
  background: transparent;
  border-radius: var(--radius-pill);
  cursor: pointer;
}
.user-trigger:focus-visible {
  outline: none;
  box-shadow: 0 0 0 var(--ring-width) var(--ring-color);
}
.user-menu {
  position: absolute;
  top: calc(100% + var(--space-2));
  right: 0;
  width: 240px;
  max-width: calc(100vw - var(--space-8));
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-lg);
  z-index: var(--z-dropdown);
  overflow: hidden;
}
.user-menu-head {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
}
.user-menu-name { font-family: var(--font-display); font-weight: var(--fw-semibold); color: var(--text-strong); }
.user-menu-email { font-size: var(--fs-sm); color: var(--text-muted); overflow: hidden; text-overflow: ellipsis; }
.user-menu-org { font-size: var(--fs-2xs); color: var(--text-faint); text-transform: uppercase; letter-spacing: 0.04em; margin-top: 2px; }
.user-menu-item {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  width: 100%;
  min-height: var(--control-md);
  padding: var(--space-3) var(--space-4);
  border: none;
  background: transparent;
  color: var(--text-body);
  font: var(--text-body-md);
  text-align: left;
  text-decoration: none;
  cursor: pointer;
  transition: background var(--dur-fast) var(--ease-standard);
}
.user-menu-item:hover { background: var(--surface-sunken); }
.user-menu-item svg { width: 18px; height: 18px; color: var(--text-muted); }
.user-menu-credit {
  padding: var(--space-2) var(--space-4);
  border-top: 1px solid var(--border-subtle);
  background: var(--surface-sunken);
}
</style>
