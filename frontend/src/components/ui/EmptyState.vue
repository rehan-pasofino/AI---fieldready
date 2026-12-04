<script setup lang="ts">
interface EmptyStateProps {
  title: string
  /** brand asset shown above the title; defaults to the navy mark */
  image?: string
  compact?: boolean
}
withDefaults(defineProps<EmptyStateProps>(), {
  image: '/brand/logos/mark-navy.svg',
  compact: false,
})
</script>

<template>
  <div class="empty" :class="{ 'empty--compact': compact }">
    <img :src="image" alt="" class="empty-mark" />
    <p class="empty-title">{{ title }}</p>
    <p v-if="$slots.default" class="empty-text"><slot /></p>
    <div v-if="$slots.action" class="empty-action"><slot name="action" /></div>
  </div>
</template>

<style scoped>
.empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-3);
  text-align: center;
  padding: var(--space-16) var(--space-6);
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-xs);
}
.empty--compact {
  padding: var(--space-8) var(--space-6);
  background: transparent;
  border: none;
  box-shadow: none;
}
.empty-mark { width: 48px; opacity: 0.5; }
.empty--compact .empty-mark { width: 36px; }
.empty-title {
  font-family: var(--font-display);
  font-weight: var(--fw-semibold);
  font-size: var(--fs-xl);
  color: var(--text-strong);
}
.empty--compact .empty-title { font-size: var(--fs-lg); }
.empty-text { color: var(--text-muted); font: var(--text-body-sm); max-width: 42ch; }
.empty-action { margin-top: var(--space-2); }
</style>
