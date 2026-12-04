<script setup lang="ts">
import { Check, Info, TriangleAlert, X } from 'lucide-vue-next'

import { useToastStore } from '../../stores/toasts'

const toasts = useToastStore()

const icons = { success: Check, error: TriangleAlert, info: Info }
</script>

<template>
  <div class="toast-host" role="status" aria-live="polite">
    <TransitionGroup name="toast">
      <div v-for="t in toasts.toasts" :key="t.id" class="toast" :class="`toast--${t.tone}`">
        <component :is="icons[t.tone]" class="toast-icon" aria-hidden="true" />
        <span class="toast-message">{{ t.message }}</span>
        <button
          v-if="t.action"
          class="toast-action"
          @click="t.action.run(); toasts.dismiss(t.id)"
        >
          {{ t.action.label }}
        </button>
        <button class="toast-dismiss" aria-label="Dismiss" @click="toasts.dismiss(t.id)">
          <X aria-hidden="true" />
        </button>
      </div>
    </TransitionGroup>
  </div>
</template>

<style scoped>
.toast-host {
  position: fixed;
  right: var(--space-5);
  bottom: var(--space-5);
  z-index: var(--z-toast);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  width: min(360px, calc(100vw - var(--space-8)));
  pointer-events: none;
}

.toast {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background: var(--navy-900);
  color: var(--text-on-navy);
  box-shadow: var(--shadow-lg);
  border-left: 3px solid var(--navy-500);
  pointer-events: auto;
}
.toast--success { border-left-color: var(--green-500); }
.toast--error { border-left-color: var(--red-500); }
.toast--info { border-left-color: var(--orange-500); }

.toast-icon {
  width: 18px;
  height: 18px;
  flex-shrink: 0;
  margin-top: 1px;
}
.toast--success .toast-icon { color: var(--green-500); }
.toast--error .toast-icon { color: var(--red-500); }
.toast--info .toast-icon { color: var(--orange-500); }

.toast-message {
  flex: 1;
  min-width: 0;
  font: var(--text-body-sm);
  color: var(--text-on-navy);
  line-height: var(--lh-normal);
}

.toast-action {
  flex-shrink: 0;
  border: none;
  background: transparent;
  color: var(--orange-500);
  font-family: var(--font-ui);
  font-size: var(--fs-sm);
  font-weight: var(--fw-semibold);
  padding: 0;
}
.toast-action:hover { text-decoration: underline; }

.toast-dismiss {
  display: inline-flex;
  border: none;
  background: transparent;
  color: var(--text-on-navy-muted);
  padding: 0;
  flex-shrink: 0;
}
.toast-dismiss:hover { color: var(--text-on-navy); }
.toast-dismiss svg { width: 16px; height: 16px; }

/* Enter/leave — inherits reduced-motion neutralization from base.css */
.toast-enter-active,
.toast-leave-active {
  transition: transform var(--dur-normal) var(--ease-out), opacity var(--dur-normal) var(--ease-out);
}
.toast-enter-from {
  transform: translateY(8px);
  opacity: 0;
}
.toast-leave-to {
  transform: translateY(8px);
  opacity: 0;
}

/* Mobile: sit above the bottom nav, centered */
@media (max-width: 1023px) {
  .toast-host {
    left: var(--space-4);
    right: var(--space-4);
    bottom: calc(var(--bottomnav-height) + var(--space-3) + env(safe-area-inset-bottom, 0px));
    width: auto;
  }
}
</style>
