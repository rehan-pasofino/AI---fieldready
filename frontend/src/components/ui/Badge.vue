<script setup lang="ts">
export type BadgeTone = 'neutral' | 'accent' | 'success' | 'warning' | 'danger' | 'info'

interface BadgeProps {
  tone?: BadgeTone
  solid?: boolean
  dot?: boolean
  size?: 'sm' | 'md'
}

withDefaults(defineProps<BadgeProps>(), {
  tone: 'neutral',
  solid: false,
  dot: false,
  size: 'md',
})
</script>

<template>
  <span class="badge" :class="[`badge--${tone}`, { 'badge--solid': solid, 'badge--sm': size === 'sm' }]">
    <span v-if="dot" class="badge-dot" />
    <slot />
  </span>
</template>

<style scoped>
.badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 24px;
  padding: 0 10px;
  border-radius: var(--radius-sm);
  font-family: var(--font-ui);
  font-weight: var(--fw-semibold);
  font-size: var(--fs-2xs);
  letter-spacing: 0.02em;
  line-height: 1;
  white-space: nowrap;
}
.badge--sm {
  height: 20px;
  padding: 0 8px;
  gap: 4px;
  font-size: var(--fs-3xs);
}

.badge-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  flex: 0 0 auto;
}

/* Soft (tinted) — default */
.badge--neutral { background: var(--neutral-100); color: var(--neutral-700); }
.badge--accent  { background: var(--orange-050); color: var(--orange-600); }
.badge--success { background: var(--green-100);  color: #146c44; }
.badge--warning { background: var(--amber-100);  color: #8a6206; }
.badge--danger  { background: var(--red-100);    color: #a12a1f; }
.badge--info    { background: var(--blue-100);   color: #1c4c94; }

/* Solid */
.badge--solid.badge--neutral { background: var(--navy-900);   color: var(--white); }
.badge--solid.badge--accent  { background: var(--orange-500); color: var(--white); }
.badge--solid.badge--success { background: var(--green-500);  color: var(--white); }
.badge--solid.badge--warning { background: var(--amber-500);  color: #3a2c04; }
.badge--solid.badge--danger  { background: var(--red-500);    color: var(--white); }
.badge--solid.badge--info    { background: var(--blue-500);   color: var(--white); }
</style>
