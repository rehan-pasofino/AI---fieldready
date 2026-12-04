<script setup lang="ts">
import { watch } from 'vue'

import ToastHost from './components/ui/ToastHost.vue'
import { useOffline, usePwaLifecycle } from './composables/usePwa'
import { setAppTitle } from './lib/branding'
import { useAuthStore } from './stores/auth'
import { useNotificationsStore } from './stores/notifications'
import { useTasksStore } from './stores/tasks'

const auth = useAuthStore()
const notifications = useNotificationsStore()
const tasks = useTasksStore()

usePwaLifecycle()
const { isOffline } = useOffline()

// White-label: the tab (and iOS Add-to-Home-Screen name) carries the org name.
watch(
  () => auth.user?.org.name,
  (name) => setAppTitle(name),
  { immediate: true }
)

// Start/stop background data (notifications poll, assigned count) with the session.
watch(
  () => auth.isAuthenticated,
  (signedIn) => {
    if (signedIn) {
      notifications.startPolling()
      void tasks.refresh()
    } else {
      notifications.stopPolling()
      tasks.reset()
    }
  },
  { immediate: true },
)
</script>

<template>
  <div v-if="isOffline" class="offline-bar" role="status">You're offline — showing the last synced data.</div>
  <RouterView v-slot="{ Component }">
    <Transition name="route" mode="out-in">
      <component :is="Component" />
    </Transition>
  </RouterView>
  <ToastHost />
</template>

<style>
/* Route transition — neutralized under reduced-motion via base.css */
.route-enter-active,
.route-leave-active {
  transition: opacity var(--dur-fast) var(--ease-standard);
}
.route-enter-from,
.route-leave-to {
  opacity: 0;
}

.offline-bar {
  position: sticky;
  top: 0;
  z-index: var(--z-sticky);
  padding: var(--space-2) var(--space-4);
  text-align: center;
  background: var(--amber-100);
  color: #8a6206;
  font: var(--text-body-sm);
  font-weight: var(--fw-semibold);
}
</style>
