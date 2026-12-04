<script setup lang="ts">
/**
 * Subtle "Powered by AICG" credit for white-labeled surfaces (sidebar footer,
 * login, invite). Shown only when a company's own logo is in use.
 */
withDefaults(defineProps<{ tone?: 'dark' | 'light' }>(), { tone: 'dark' })
</script>

<template>
  <span class="powered-by" :class="`powered-by--${tone}`">
    Powered by
    <img src="/brand/logos/mark-navy.svg" alt="" class="powered-by-mark" />
    <span class="powered-by-word">AICG</span>
  </span>
</template>

<style scoped>
.powered-by {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-family: var(--font-ui);
  font-size: var(--fs-3xs);
  text-transform: uppercase;
  letter-spacing: var(--ls-wide);
}
.powered-by-mark {
  width: 13px;
  height: auto;
}
.powered-by-word {
  font-weight: var(--fw-bold);
  letter-spacing: var(--ls-snug);
}
.powered-by--dark {
  color: var(--neutral-400);
}
.powered-by--light {
  color: rgba(255, 255, 255, 0.55);
}
</style>
