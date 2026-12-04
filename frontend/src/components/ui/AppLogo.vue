<script setup lang="ts">
/**
 * White-label org lockup. Precedence:
 *  1. `src` (the company's own logo) + org name
 *  2. org-name MONOGRAM tile (initials) + org name — no AICG anywhere
 *  3. `platform` — the AICG mark + wordmark (operator surfaces ONLY:
 *     the superadmin console; never rendered to client users)
 *  4. nothing (no org context, e.g. the apex login page)
 * A failed logo image falls back to the monogram, not to AICG.
 */
import { computed, ref } from 'vue'

import { initials } from '../../lib/branding'

interface AppLogoProps {
  /** platform (AICG) lockup — operator surfaces only */
  platform?: boolean
  /** mark color variant (platform lockup) */
  mark?: 'orange' | 'white' | 'navy'
  /** text color */
  tone?: 'dark' | 'light'
  /** org name shown alongside the logo/monogram */
  org?: string
  /** white-label: a company's own logo image URL */
  src?: string | null
  size?: 'sm' | 'md'
  /** render the org-name text next to the mark (sidebar shows mark only) */
  showName?: boolean
}

const props = withDefaults(defineProps<AppLogoProps>(), {
  platform: false,
  mark: 'orange',
  tone: 'dark',
  size: 'md',
  showName: true,
})

const failed = ref(false)
const showCustom = computed(() => !!props.src && !failed.value)
const monogram = computed(() =>
  !props.platform && !showCustom.value && props.org ? initials(props.org) : ''
)
</script>

<template>
  <span class="logo" :class="[`logo--${size}`, `logo--${tone}`]">
    <img
      v-if="showCustom"
      :src="src!"
      alt=""
      class="logo-mark logo-mark--org"
      @error="failed = true"
    />
    <span
      v-else-if="monogram"
      class="logo-monogram"
      :class="{ 'logo-monogram--wide': monogram.length > 2 }"
      aria-hidden="true"
      >{{ monogram }}</span
    >
    <img v-else-if="platform" :src="`/brand/logos/mark-${mark}.svg`" alt="" class="logo-mark" />
    <span v-if="showName && (platform || org)" class="logo-text">
      <span v-if="platform" class="logo-word">AICG</span>
      <span v-if="org" class="logo-org logo-org--lead">{{ org }}</span>
    </span>
  </span>
</template>

<style scoped>
.logo {
  display: inline-flex;
  align-items: center;
  gap: var(--space-3);
}

.logo-mark {
  width: 30px;
  height: auto;
  flex: 0 0 auto;
}
.logo--sm .logo-mark {
  width: 24px;
}
/* A company's own logo can be square or a wide lockup — bound it by height and
   let width follow, so it never blows out the sidebar/topbar. */
.logo-mark--org {
  width: auto;
  height: 30px;
  max-width: 150px;
  object-fit: contain;
}
.logo--sm .logo-mark--org {
  height: 24px;
  max-width: 120px;
}

/* Monogram tile: the org's initials when there's no logo. On light ground it's
   navy; on the navy sidebar it steps up to a lighter panel so it stays visible. */
.logo-monogram {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  flex: 0 0 auto;
  border-radius: var(--radius-sm);
  background: var(--navy-900);
  color: var(--white);
  font-family: var(--font-display);
  font-weight: var(--fw-bold);
  font-size: var(--fs-2xs);
  letter-spacing: 0.02em;
}
.logo--sm .logo-monogram {
  width: 24px;
  height: 24px;
  font-size: 10px;
}
.logo-monogram--wide {
  font-size: 9px;
  letter-spacing: 0;
}
.logo--sm .logo-monogram--wide {
  font-size: 8px;
}
.logo--light .logo-monogram {
  background: var(--navy-700);
  border: 1px solid rgba(255, 255, 255, 0.18);
}
/* On navy (sidebar), org logos sit on a white tile — client marks are drawn
 * for light paper (JAG's dark-teal wordmark was near-invisible on navy).
 * Sized to the WCR-prototype lockup the client approved: ~44px artwork in a
 * generous tile, prominent in the 216px sidebar. */
.logo--light .logo-mark--org {
  background: var(--white);
  border-radius: var(--radius-md);
  padding: 10px 14px;
  height: 64px; /* ~44px artwork + tile padding */
  max-width: 180px;
}
.logo--light.logo--sm .logo-mark--org {
  padding: 6px 10px;
  height: 44px;
  max-width: 148px;
}

.logo-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  line-height: 1;
}

.logo-word {
  font-family: var(--font-display);
  font-weight: var(--fw-bold);
  font-size: var(--fs-lg);
  letter-spacing: var(--ls-snug);
}
.logo--sm .logo-word {
  font-size: var(--fs-md);
}
.logo--dark .logo-word {
  color: var(--text-strong);
}
.logo--light .logo-word {
  color: var(--white);
}

.logo-org {
  font-family: var(--font-ui);
  font-weight: var(--fw-semibold);
  font-size: var(--fs-3xs);
  text-transform: uppercase;
  letter-spacing: var(--ls-wide);
  color: var(--neutral-400);
}
/* The org name is the wordmark now (white-label) — give it real presence. */
.logo-org--lead {
  font-family: var(--font-display);
  font-weight: var(--fw-bold);
  font-size: var(--fs-lg);
  text-transform: none;
  letter-spacing: var(--ls-snug);
}
.logo--sm .logo-org--lead {
  font-size: var(--fs-md);
}
.logo--dark .logo-org--lead {
  color: var(--text-strong);
}
.logo--light .logo-org--lead {
  color: var(--white);
}
</style>
