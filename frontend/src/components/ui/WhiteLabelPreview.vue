<script setup lang="ts">
/**
 * Live, non-interactive mockup of how an org's white-label logo looks in the app
 * shell (sidebar) and on the login page. Reuses the real AppLogo/PoweredBy so the
 * lockup matches production. When `logo` is null it shows the monogram fallback.
 */
import AppLogo from './AppLogo.vue'
import PoweredBy from './PoweredBy.vue'

withDefaults(defineProps<{ logo?: string | null; orgName?: string }>(), {
  logo: null,
  orgName: '',
})

const NAV = ['Dashboard', 'Assigned to me', 'SOP Assistant', 'Settings']
</script>

<template>
  <div class="wl">
    <!-- Sidebar / in-app -->
    <div class="wl-frame">
      <p class="wl-caption">In-app sidebar</p>
      <div class="wl-sidebar">
        <div class="wl-side-head">
          <AppLogo mark="orange" tone="light" size="sm" :org="orgName" :src="logo" :show-name="false" />
        </div>
        <div class="wl-nav">
          <div
            v-for="(item, i) in NAV"
            :key="item"
            class="wl-nav-item"
            :class="{ 'wl-nav-item--active': i === 0 }"
          >
            <span class="wl-nav-dot" aria-hidden="true" />
            {{ item }}
          </div>
        </div>
        <div v-if="logo" class="wl-side-foot">
          <PoweredBy tone="light" />
        </div>
      </div>
    </div>

    <!-- Login page -->
    <div class="wl-frame">
      <p class="wl-caption">Login page</p>
      <div class="wl-login">
        <div class="wl-login-brand">
          <img v-if="logo" :src="logo" alt="" class="wl-login-logo" />
          <img v-else src="/brand/logos/mark-orange.svg" alt="" class="wl-login-mark" />
          <span class="wl-login-eyebrow">{{ orgName || 'Intelligent Construction' }}</span>
        </div>
        <div class="wl-login-card">
          <p class="wl-login-title">Sign in to {{ orgName || 'your workspace' }}</p>
          <div class="wl-btn">Continue with Google</div>
          <div class="wl-btn">Continue with Microsoft</div>
          <PoweredBy v-if="logo" tone="dark" class="wl-login-credit" />
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.wl {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr);
  gap: var(--space-4);
}
.wl-frame { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; }
.wl-caption {
  font: var(--text-label);
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: var(--ls-wide);
}

/* Sidebar mock */
.wl-sidebar {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-height: 190px;
  padding: var(--space-3);
  background: var(--navy-900);
  border-radius: var(--radius-md);
  overflow: hidden;
}
/* Matches the real sidebar header: logo centered in the navy column */
.wl-side-head {
  display: flex;
  justify-content: center;
  padding-bottom: var(--space-2);
  border-bottom: 1px solid var(--navy-700);
}
.wl-nav { display: flex; flex-direction: column; gap: 2px; flex: 1; padding-top: var(--space-1); }
.wl-nav-item {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: 6px var(--space-2);
  border-radius: var(--radius-sm);
  font: var(--text-body-sm);
  color: var(--text-on-navy-muted);
}
.wl-nav-item--active { background: rgba(231, 71, 21, 0.14); color: var(--white); }
.wl-nav-dot { width: 8px; height: 8px; border-radius: 50%; background: currentColor; opacity: 0.6; }
.wl-nav-item--active .wl-nav-dot { background: var(--orange-500); opacity: 1; }
.wl-side-foot { padding-top: var(--space-2); border-top: 1px solid var(--navy-700); text-align: center; }

/* Login mock */
.wl-login {
  display: grid;
  grid-template-columns: 0.9fr 1.1fr;
  min-height: 190px;
  border-radius: var(--radius-md);
  overflow: hidden;
  border: 1px solid var(--border-subtle);
}
.wl-login-brand {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-3);
  background: var(--navy-900);
}
.wl-login-logo {
  width: auto;
  height: 34px;
  max-width: 100%;
  object-fit: contain;
  align-self: flex-start;
  /* mirrors the real login panel's white tile */
  background: var(--white);
  border-radius: var(--radius-sm);
  padding: 4px 6px;
}
.wl-login-mark { width: 34px; height: auto; }
.wl-login-eyebrow {
  font: var(--text-caption);
  font-weight: var(--fw-semibold);
  text-transform: uppercase;
  letter-spacing: var(--ls-wide);
  color: var(--neutral-300);
}
.wl-login-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  justify-content: center;
  padding: var(--space-4);
  background: var(--surface-card);
}
.wl-login-title { font-family: var(--font-display); font-weight: var(--fw-semibold); color: var(--text-strong); }
.wl-btn {
  padding: 7px var(--space-3);
  border: 1.5px solid var(--border-default);
  border-radius: var(--radius-md);
  font: var(--text-body-sm);
  color: var(--text-muted);
  text-align: center;
}
.wl-login-credit { margin-top: var(--space-1); }

@media (max-width: 720px) {
  .wl { grid-template-columns: minmax(0, 1fr); }
}
</style>
