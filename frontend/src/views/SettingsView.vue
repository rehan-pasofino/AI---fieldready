<script setup lang="ts">
import { ChevronRight, Download, Plug, ShieldCheck, Smartphone } from 'lucide-vue-next'

import AppLayout from '../components/layout/AppLayout.vue'
import AppButton from '../components/ui/AppButton.vue'
import AppCard from '../components/ui/AppCard.vue'
import { useInstallPrompt } from '../composables/usePwa'
import { ADMIN_NAV_ITEMS, INTEGRATIONS_NAV } from '../lib/nav'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const { canInstall, promptInstall } = useInstallPrompt()

// One-line captions for the nav rows (keyed by label; nav.ts stays lean)
const CAPTIONS: Record<string, string> = {
  Integrations: 'Fireflies and Read.ai notetaker connections',
  Team: 'Invite teammates, change roles, manage invitations',
}
</script>

<template>
  <AppLayout>
    <div class="settings">
      <header class="page-head">
        <p class="page-eyebrow label">Settings</p>
        <p class="page-sub">Your workspace, connections, and administration.</p>
      </header>

      <AppCard v-if="canInstall">
        <div class="install-row">
          <div>
            <h2 class="card-title">
              <Smartphone class="title-ic" aria-hidden="true" />
              Install the app
            </h2>
            <p class="card-sub">Add it to your home screen for one-tap access in the field.</p>
          </div>
          <AppButton @click="promptInstall">
            <template #icon><Download /></template>
            Install app
          </AppButton>
        </div>
      </AppCard>

      <AppCard>
        <h2 class="card-title">
          <Plug class="title-ic" aria-hidden="true" />
          Connections
        </h2>
        <p class="card-sub">Connect a meeting notetaker to your workspace.</p>
        <nav class="link-rows">
          <RouterLink :to="INTEGRATIONS_NAV.to" class="link-row admin-link">
            <span class="row-ic-wrap">
              <component :is="INTEGRATIONS_NAV.icon" class="row-ic" aria-hidden="true" />
            </span>
            <span class="link-main">
              <span class="link-label">{{ INTEGRATIONS_NAV.label }}</span>
              <span class="link-caption">{{ CAPTIONS[INTEGRATIONS_NAV.label] }}</span>
            </span>
            <ChevronRight class="link-chevron" aria-hidden="true" />
          </RouterLink>
        </nav>
      </AppCard>

      <AppCard v-if="auth.isAdmin">
        <h2 class="card-title">
          <ShieldCheck class="title-ic" aria-hidden="true" />
          Administration
        </h2>
        <p class="card-sub">Manage your organization's team.</p>
        <nav class="link-rows">
          <RouterLink v-for="item in ADMIN_NAV_ITEMS" :key="item.to" :to="item.to" class="link-row admin-link">
            <span class="row-ic-wrap">
              <component :is="item.icon" class="row-ic" aria-hidden="true" />
            </span>
            <span class="link-main">
              <span class="link-label">{{ item.label }}</span>
              <span class="link-caption">{{ CAPTIONS[item.label] }}</span>
            </span>
            <ChevronRight class="link-chevron" aria-hidden="true" />
          </RouterLink>
        </nav>
      </AppCard>
    </div>
  </AppLayout>
</template>

<style scoped>
.settings {
  display: flex;
  flex-direction: column;
  gap: var(--space-5);
  max-width: var(--readable-max-width);
}

.page-eyebrow { margin-bottom: var(--space-2); }
.page-sub {
  font: var(--text-body);
  color: var(--text-muted);
  max-width: 52ch;
}

.card-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-family: var(--font-ui);
  font-size: var(--fs-lg);
  font-weight: var(--fw-bold);
  letter-spacing: var(--ls-snug);
}
.title-ic { width: 18px; height: 18px; color: var(--navy-700); }
.card-sub { font: var(--text-caption); color: var(--text-muted); }

.settings :deep(.card) { display: flex; flex-direction: column; gap: var(--space-4); }

.install-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}
.install-row .card-sub { margin-top: 2px; }

.link-rows { display: flex; flex-direction: column; gap: var(--space-2); }
.link-row {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-3);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  color: var(--text-strong);
  text-decoration: none;
  transition: border-color var(--dur-fast) var(--ease-standard),
    background var(--dur-fast) var(--ease-standard);
}
.link-row:hover { border-color: var(--border-strong); background: var(--surface-app); }

.row-ic-wrap {
  width: 36px;
  height: 36px;
  border-radius: var(--radius-md);
  background: var(--neutral-100);
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
}
.row-ic { width: 18px; height: 18px; color: var(--navy-700); }

.link-main { display: flex; flex-direction: column; gap: 1px; flex: 1; min-width: 0; }
.link-label {
  font-family: var(--font-ui);
  font-size: var(--fs-sm);
  font-weight: var(--fw-semibold);
}
.link-caption { font: var(--text-caption); color: var(--text-muted); }
.link-chevron { width: 16px; height: 16px; color: var(--text-muted); flex-shrink: 0; }
</style>
