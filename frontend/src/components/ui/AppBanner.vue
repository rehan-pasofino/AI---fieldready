<script setup lang="ts">
interface AppBannerProps {
  tone?: 'error' | 'success' | 'warning' | 'info'
}
const props = withDefaults(defineProps<AppBannerProps>(), { tone: 'error' })
const role = props.tone === 'error' ? 'alert' : 'status'
</script>

<template>
  <p class="banner" :class="`banner--${tone}`" :role="role">
    <slot />
  </p>
</template>

<style scoped>
.banner {
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  font: var(--text-body-sm);
}
.banner--error { background: var(--red-100); color: #a12a1f; }
.banner--success { background: var(--green-100); color: #146c44; }
.banner--warning { background: var(--amber-100); color: #8a6206; }
.banner--info { background: var(--blue-100); color: #1c4c94; }
</style>
