<script setup lang="ts">
// Navy hint shown on hover OR KEYBOARD focus, wrapping a single trigger.
// CSS-only (no JS state): :hover / :has(:focus-visible) on the wrapper — tap
// focus is deliberately excluded (on touch the tooltip would stick until the
// next tap: the mobile notification-bell bug), and touch-only devices hide
// tooltips entirely. Supplementary only — the trigger must carry its own
// accessible name (e.g. an IconButton).
interface TooltipProps {
  label: string
  side?: 'top' | 'bottom' | 'left' | 'right'
}

withDefaults(defineProps<TooltipProps>(), {
  side: 'top',
})
</script>

<template>
  <span class="tt">
    <slot />
    <span class="tt-label" :class="`tt-label--${side}`" role="tooltip">{{ label }}</span>
  </span>
</template>

<style scoped>
.tt {
  position: relative;
  display: inline-flex;
}

.tt-label {
  position: absolute;
  z-index: var(--z-tooltip);
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--navy-900);
  color: var(--paper);
  font: var(--fw-medium) var(--fs-xs) var(--font-ui);
  line-height: 1.3;
  white-space: nowrap;
  box-shadow: var(--shadow-md);
  pointer-events: none;
  opacity: 0;
  transition:
    opacity var(--dur-fast) var(--ease-out),
    transform var(--dur-fast) var(--ease-out);
}

.tt:hover .tt-label,
.tt:has(:focus-visible) .tt-label {
  opacity: 1;
}

/* Positioning — offset 8px off the named side, centered on the cross axis. */
.tt-label--top {
  bottom: 100%;
  left: 50%;
  transform: translate(-50%, 4px);
  margin-bottom: var(--space-2);
}
.tt:hover .tt-label--top,
.tt:has(:focus-visible) .tt-label--top {
  transform: translate(-50%, 0);
}

.tt-label--bottom {
  top: 100%;
  left: 50%;
  transform: translate(-50%, -4px);
  margin-top: var(--space-2);
}
.tt:hover .tt-label--bottom,
.tt:has(:focus-visible) .tt-label--bottom {
  transform: translate(-50%, 0);
}

.tt-label--left {
  right: 100%;
  top: 50%;
  transform: translate(4px, -50%);
  margin-right: var(--space-2);
}
.tt:hover .tt-label--left,
.tt:has(:focus-visible) .tt-label--left {
  transform: translate(0, -50%);
}

.tt-label--right {
  left: 100%;
  top: 50%;
  transform: translate(-4px, -50%);
  margin-left: var(--space-2);
}
.tt:hover .tt-label--right,
.tt:has(:focus-visible) .tt-label--right {
  transform: translate(0, -50%);
}

/* Touch-only devices: hover hints do not exist there — never show the label
   (a tap would otherwise pin it until the next tap elsewhere). */
@media (hover: none) and (pointer: coarse) {
  .tt-label { display: none; }
}
</style>
