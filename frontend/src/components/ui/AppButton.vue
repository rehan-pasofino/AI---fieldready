<script setup lang="ts">
import { LoaderCircle } from 'lucide-vue-next'

interface AppButtonProps {
  variant?: 'primary' | 'secondary' | 'outline' | 'ghost' | 'danger'
  size?: 'sm' | 'md' | 'lg'
  type?: 'button' | 'submit'
  block?: boolean
  disabled?: boolean
  loading?: boolean
}

withDefaults(defineProps<AppButtonProps>(), {
  variant: 'primary',
  size: 'md',
  type: 'button',
  block: false,
  disabled: false,
  loading: false,
})
</script>

<template>
  <button
    :type="type"
    :disabled="disabled || loading"
    class="btn"
    :class="[`btn--${variant}`, `btn--${size}`, { 'btn--block': block }]"
  >
    <LoaderCircle v-if="loading" class="btn-spinner" aria-hidden="true" />
    <slot v-else name="icon" />
    <slot />
  </button>
</template>

<style scoped>
.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-md);
  font-family: var(--font-ui);
  font-weight: var(--fw-semibold);
  letter-spacing: var(--ls-snug);
  line-height: 1;
  white-space: nowrap;
  user-select: none;
  border: 1px solid transparent;
  transition:
    background var(--dur-fast) var(--ease-standard),
    border-color var(--dur-fast) var(--ease-standard),
    transform var(--dur-fast) var(--ease-standard);
}

.btn--block {
  display: flex;
  width: 100%;
}

.btn:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}

.btn:not(:disabled):active {
  transform: translateY(1px);
}

/* Sizes — md meets the 44px tap target */
.btn--sm {
  height: var(--control-sm);
  padding: 0 var(--space-4);
  font-size: var(--fs-sm);
  gap: 7px;
}
.btn--md {
  height: var(--control-md);
  padding: 0 var(--space-5);
  font-size: var(--fs-md);
  gap: 9px;
}
.btn--lg {
  height: var(--control-lg);
  padding: 0 var(--space-8);
  font-size: var(--fs-lg);
  gap: 10px;
}

/* Variants */
.btn--primary {
  background: var(--orange-500);
  color: var(--white);
  border-color: var(--orange-500);
}
.btn--primary:not(:disabled):hover {
  background: var(--orange-400);
  border-color: var(--orange-400);
}
.btn--primary:not(:disabled):active {
  background: var(--orange-600);
  border-color: var(--orange-600);
}

.btn--secondary {
  background: var(--navy-900);
  color: var(--paper);
  border-color: var(--navy-900);
}
.btn--secondary:not(:disabled):hover {
  background: var(--navy-700);
  border-color: var(--navy-700);
}
.btn--secondary:not(:disabled):active {
  background: var(--navy-850);
  border-color: var(--navy-850);
}

.btn--outline {
  background: transparent;
  color: var(--navy-900);
  border: 1.5px solid var(--border-default);
}
.btn--outline:not(:disabled):hover {
  background: var(--neutral-50);
  border-color: var(--navy-900);
}
.btn--outline:not(:disabled):active {
  background: var(--neutral-100);
}

.btn--ghost {
  background: transparent;
  color: var(--navy-900);
}
.btn--ghost:not(:disabled):hover {
  background: var(--neutral-100);
}
.btn--ghost:not(:disabled):active {
  background: var(--neutral-200);
}

.btn--danger {
  background: var(--red-500);
  color: var(--white);
  border-color: var(--red-500);
}
.btn--danger:not(:disabled):hover {
  filter: brightness(0.92);
}

.btn-spinner {
  width: 1em;
  height: 1em;
  animation: btn-spin 0.7s linear infinite;
}

@keyframes btn-spin {
  to {
    transform: rotate(360deg);
  }
}

:deep(svg) {
  width: 1.15em;
  height: 1.15em;
}
</style>
