<script setup lang="ts">
interface SkeletonProps {
  /** css width / height, e.g. "60%", "1.2rem" */
  width?: string
  height?: string
  radius?: string
}
withDefaults(defineProps<SkeletonProps>(), {
  width: '100%',
  height: '1rem',
  radius: 'var(--radius-sm)',
})
</script>

<template>
  <span
    class="skeleton"
    :style="{ width, height, borderRadius: radius }"
    aria-hidden="true"
  />
</template>

<style scoped>
.skeleton {
  display: block;
  background: linear-gradient(
    100deg,
    var(--neutral-100) 30%,
    var(--neutral-200) 50%,
    var(--neutral-100) 70%
  );
  background-size: 200% 100%;
  animation: skeleton-shimmer 1.3s ease-in-out infinite;
}

@keyframes skeleton-shimmer {
  from { background-position: 200% 0; }
  to { background-position: -200% 0; }
}

@media (prefers-reduced-motion: reduce) {
  .skeleton {
    animation: none;
    background: var(--neutral-100);
  }
}
</style>
