<script setup lang="ts">
interface AppCardProps {
  variant?: 'default' | 'elevated' | 'inverse' | 'accent'
  padding?: 'sm' | 'md' | 'lg' | 'none'
  interactive?: boolean
}

withDefaults(defineProps<AppCardProps>(), {
  variant: 'default',
  padding: 'md',
  interactive: false,
})
</script>

<template>
  <div
    class="card"
    :class="[`card--${variant}`, `card--pad-${padding}`, { 'card--interactive': interactive }]"
  >
    <slot />
  </div>
</template>

<style scoped>
.card {
  border-radius: var(--radius-lg);
  transition:
    box-shadow var(--dur-normal) var(--ease-standard),
    transform var(--dur-normal) var(--ease-standard);
}

.card--pad-none { padding: 0; }
.card--pad-sm { padding: var(--space-4); }
.card--pad-md { padding: var(--space-6); }
.card--pad-lg { padding: var(--space-8); }

.card--default {
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-xs);
  color: var(--text-body);
}

.card--elevated {
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-md);
  color: var(--text-body);
}

.card--inverse {
  background: var(--navy-900);
  border: 1px solid var(--navy-700);
  box-shadow: var(--shadow-md);
  color: var(--text-on-navy);
}

.card--accent {
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-left: 3px solid var(--orange-500);
  box-shadow: var(--shadow-xs);
  color: var(--text-body);
}

.card--interactive {
  cursor: pointer;
}
.card--interactive:hover {
  transform: translateY(-2px);
  box-shadow: var(--shadow-lg);
}
</style>
