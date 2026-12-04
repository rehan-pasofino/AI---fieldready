<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'

import PoweredBy from '../components/ui/PoweredBy.vue'
import { apiGet } from '../lib/api'
import { initials, setAppTitle } from '../lib/branding'
import { startLogin } from '../lib/login'

interface PublicInvite {
  email: string
  role: string
  org_name: string
  valid: boolean
  logo: string | null
}

const route = useRoute()
const token = route.params.token as string
const invite = ref<PublicInvite | null>(null)
const error = ref<string | null>(null)
const loading = ref(true)

onMounted(async () => {
  const res = await apiGet<PublicInvite>(`/api/invites/${token}`)
  if (!res.success || !res.data) error.value = res.error ?? 'This invitation link is not valid.'
  else if (!res.data.valid) error.value = 'This invitation has expired or was already used.'
  else {
    invite.value = res.data
    setAppTitle(res.data?.org_name)
  }
  loading.value = false
})

function accept(provider: 'microsoft' | 'google') {
  startLogin(provider, token)
}
function onLogoError() {
  if (invite.value) invite.value = { ...invite.value, logo: null }
}
</script>

<template>
  <main class="invite">
    <section class="invite-card">
      <img src="/brand/graphics/bg-motif.svg" alt="" class="invite-motif" aria-hidden="true" />
      <img
        v-if="invite?.logo"
        :src="invite.logo"
        alt=""
        class="invite-mark invite-mark--org"
        @error="onLogoError"
      />
      <span
        v-else-if="invite?.org_name"
        class="invite-monogram"
        :class="{ 'invite-monogram--wide': initials(invite.org_name).length > 2 }"
        aria-hidden="true"
        >{{ initials(invite.org_name) }}</span
      >

      <template v-if="loading">
        <p class="invite-loading">Loading your invitation…</p>
      </template>

      <template v-else-if="error">
        <h1 class="invite-title">Invitation unavailable</h1>
        <p class="invite-error" role="alert">{{ error }}</p>
        <RouterLink to="/login" class="invite-back">Go to sign in</RouterLink>
      </template>

      <template v-else-if="invite">
        <p class="label invite-eyebrow">You're invited</p>
        <h1 class="invite-title">Join {{ invite.org_name }}</h1>
        <p class="invite-sub">
          You've been invited as <strong>{{ invite.role.replace(/_/g, ' ') }}</strong> using
          <strong>{{ invite.email }}</strong>. Sign in with that email to accept.
        </p>

        <div class="invite-buttons">
          <button type="button" class="provider-button" @click="accept('microsoft')">
            <svg class="provider-logo" viewBox="0 0 21 21" aria-hidden="true">
              <rect x="1" y="1" width="9" height="9" fill="#F25022" />
              <rect x="11" y="1" width="9" height="9" fill="#7FBA00" />
              <rect x="1" y="11" width="9" height="9" fill="#00A4EF" />
              <rect x="11" y="11" width="9" height="9" fill="#FFB900" />
            </svg>
            Continue with Microsoft
          </button>
          <button type="button" class="provider-button" @click="accept('google')">
            <svg class="provider-logo" viewBox="0 0 48 48" aria-hidden="true">
              <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
              <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
              <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
              <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
            </svg>
            Continue with Google
          </button>
        </div>
        <PoweredBy tone="dark" class="invite-credit" />
      </template>
    </section>
  </main>
</template>

<style scoped>
.invite {
  min-height: 100vh;
  display: grid;
  place-items: center;
  padding: var(--space-4);
  background: var(--surface-app);
}
.invite-card {
  position: relative;
  overflow: hidden;
  width: 100%;
  max-width: 420px;
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-md);
  padding: var(--space-10);
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.invite-motif {
  position: absolute;
  right: -20%;
  top: -20%;
  width: 55%;
  opacity: 0.04;
  pointer-events: none;
}
.invite-mark {
  position: relative;
  width: 44px;
  height: auto;
  margin-bottom: var(--space-2);
}
.invite-mark--org {
  width: auto;
  height: 44px;
  max-width: 200px;
  max-height: 56px;
  object-fit: contain;
}
/* No logo yet: the org's initials on a navy tile */
.invite-monogram {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  margin-bottom: var(--space-2);
  border-radius: var(--radius-md);
  background: var(--navy-900);
  color: var(--white);
  font-family: var(--font-display);
  font-weight: var(--fw-bold);
  font-size: var(--fs-md);
}
.invite-monogram--wide {
  font-size: var(--fs-xs);
}
.invite-credit { position: relative; margin-top: var(--space-3); }
.invite-eyebrow { position: relative; letter-spacing: var(--ls-wider); }
.invite-title { position: relative; font: var(--text-h3); }
.invite-sub { position: relative; color: var(--text-muted); font: var(--text-body-md); }
.invite-loading { color: var(--text-muted); }
.invite-error {
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background: var(--red-100);
  color: #a12a1f;
  font: var(--text-body-sm);
}
.invite-back { font-family: var(--font-ui); font-weight: var(--fw-semibold); font-size: var(--fs-sm); }

.invite-buttons {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  margin-top: var(--space-3);
}
.provider-button {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  min-height: var(--control-md);
  background: var(--surface-card);
  border: 1.5px solid var(--border-default);
  border-radius: var(--radius-md);
  font-family: var(--font-ui);
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
  color: var(--text-strong);
  transition:
    background var(--dur-fast) var(--ease-standard),
    border-color var(--dur-fast) var(--ease-standard);
}
.provider-button:hover {
  background: var(--neutral-50);
  border-color: var(--navy-900);
}
.provider-logo { width: 20px; height: 20px; flex-shrink: 0; }
</style>
