<script setup lang="ts">
import { computed } from 'vue'

interface UserAvatarProps {
  name: string
  size?: 'sm' | 'md'
  tone?: 'accent' | 'navy' | 'neutral'
}
const props = withDefaults(defineProps<UserAvatarProps>(), {
  size: 'md',
  tone: 'accent',
})

const initials = computed(() =>
  props.name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]!.toUpperCase())
    .join(''),
)
</script>

<template>
  <span class="avatar" :class="[`avatar--${size}`, `avatar--${tone}`]" :aria-label="name" role="img">
    {{ initials }}
  </span>
</template>

<style scoped>
.avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-pill);
  font-family: var(--font-ui);
  font-weight: var(--fw-semibold);
  flex-shrink: 0;
}
.avatar--md { width: var(--space-8); height: var(--space-8); font-size: var(--fs-2xs); }
.avatar--sm { width: 28px; height: 28px; font-size: var(--fs-3xs); }

.avatar--accent { background: var(--orange-500); color: var(--text-on-accent); }
.avatar--navy { background: var(--navy-700); color: var(--white); }
.avatar--neutral { background: var(--neutral-200); color: var(--navy-800); }
</style>
