<script setup lang="ts">
// Square, icon-only button. Mirrors AppButton's variant tokens but sized as a
// square control. `label` is REQUIRED — it's the accessible name (there is no
// visible text) and the hover title.
//
// inheritAttrs stays TRUE (the default) so disclosure ARIA
// (aria-haspopup/controls/expanded) and an extra `class` fall through to the
// <button>. Callers like the topbar bell rely on this.
interface IconButtonProps {
  label: string
  variant?: 'primary' | 'secondary' | 'outline' | 'ghost'
  size?: 'sm' | 'md' | 'lg'
  type?: 'button' | 'submit'
  disabled?: boolean
  /** Set false when wrapping in <Tooltip> to avoid a duplicate native title. */
  showTitle?: boolean
}

withDefaults(defineProps<IconButtonProps>(), {
  variant: 'ghost',
  size: 'md',
  type: 'button',
  disabled: false,
  showTitle: true,
})
</script>

<template>
  <button
    :type="type"
    :disabled="disabled"
    :aria-label="label"
    :title="showTitle ? label : undefined"
    class="icon-btn"
    :class="[`icon-btn--${variant}`, `icon-btn--${size}`]"
  >
    <slot />
  </button>
</template>

<style scoped>
.icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  border-radius: var(--radius-md);
  border: 1px solid transparent;
  transition:
    background var(--dur-fast) var(--ease-standard),
    border-color var(--dur-fast) var(--ease-standard),
    transform var(--dur-fast) var(--ease-standard);
}

.icon-btn:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}
.icon-btn:not(:disabled):active {
  transform: translateY(1px);
}

/* Sizes — square controls; md meets the 44px tap target */
.icon-btn--sm {
  width: var(--control-sm);
  height: var(--control-sm);
}
.icon-btn--sm :deep(svg) {
  width: 18px;
  height: 18px;
}
.icon-btn--md {
  width: var(--control-md);
  height: var(--control-md);
}
.icon-btn--md :deep(svg) {
  width: 20px;
  height: 20px;
}
.icon-btn--lg {
  width: var(--control-lg);
  height: var(--control-lg);
}
.icon-btn--lg :deep(svg) {
  width: 22px;
  height: 22px;
}

/* Variants — reuse AppButton's token set */
.icon-btn--primary {
  background: var(--orange-500);
  color: var(--white);
  border-color: var(--orange-500);
}
.icon-btn--primary:not(:disabled):hover {
  background: var(--orange-400);
  border-color: var(--orange-400);
}
.icon-btn--primary:not(:disabled):active {
  background: var(--orange-600);
  border-color: var(--orange-600);
}

.icon-btn--secondary {
  background: var(--navy-900);
  color: var(--paper);
  border-color: var(--navy-900);
}
.icon-btn--secondary:not(:disabled):hover {
  background: var(--navy-700);
  border-color: var(--navy-700);
}

.icon-btn--outline {
  background: transparent;
  color: var(--navy-900);
  border: 1.5px solid var(--border-default);
}
.icon-btn--outline:not(:disabled):hover {
  background: var(--neutral-50);
  border-color: var(--navy-900);
}

.icon-btn--ghost {
  background: transparent;
  color: var(--text-body);
}
.icon-btn--ghost:not(:disabled):hover {
  background: var(--neutral-100);
}
.icon-btn--ghost:not(:disabled):active {
  background: var(--neutral-200);
}
</style>
