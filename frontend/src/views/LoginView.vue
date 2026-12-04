<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import PoweredBy from '../components/ui/PoweredBy.vue'
import { apiGet } from '../lib/api'
import { initials, setAppTitle } from '../lib/branding'
import { startLogin } from '../lib/login'
import { useAuthStore } from '../stores/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

// White-label: on a company's own subdomain ({slug}.app.aicgbuilds.com), show
// that org's logo/name before login. Derived from the host (same math as the
// tenant-suffix elsewhere); apex/dev host → no org → AICG default.
const orgName = ref<string | null>(null)
const orgLogo = ref<string | null>(null)

function currentSlug(): string | null {
  const appHost = import.meta.env.VITE_APP_ORIGIN
    ? new URL(import.meta.env.VITE_APP_ORIGIN).host
    : window.location.host
  const host = window.location.host
  if (host === appHost || !host.endsWith(`.${appHost}`)) return null
  const slug = host.slice(0, host.length - appHost.length - 1)
  return slug && slug !== 'www' ? slug : null
}

// Installed-PWA rescue (Android CCT trap): signing in navigates to the apex
// host — out of the installed app's scope — so Android ejects the OAuth trip
// into a Custom Tab and the standalone window stays parked on this login
// page. The session cookie the CCT sets spans the app subdomains, so when the
// user closes the Custom Tab (its top-left ✕) and the app regains focus, we
// re-check the session and walk them straight in instead of stranding them
// on a stale login screen (which read as "it logged me out").
let resuming = false
async function resumeIfSignedIn() {
  if (resuming || document.visibilityState === 'hidden') return
  resuming = true
  try {
    await auth.fetchSession()
    if (auth.isAuthenticated) void router.replace('/dashboard')
  } finally {
    resuming = false
  }
}

onMounted(async () => {
  document.addEventListener('visibilitychange', resumeIfSignedIn)
  window.addEventListener('focus', resumeIfSignedIn)

  const slug = currentSlug()
  if (!slug) return
  const res = await apiGet<{ name: string | null; logo: string | null }>(
    `/api/public/branding/${slug}`,
  )
  if (res.data) {
    orgName.value = res.data.name
    orgLogo.value = res.data.logo
    setAppTitle(res.data.name)
  }
})

onUnmounted(() => {
  document.removeEventListener('visibilitychange', resumeIfSignedIn)
  window.removeEventListener('focus', resumeIfSignedIn)
})

const ERROR_MESSAGES: Record<string, string> = {
  not_invited: "This email doesn't have access yet. Ask your org admin for an invitation.",
  invite_invalid: 'That invitation is no longer valid. Ask your org admin to send a new one.',
  unverified_email: "Your account's email isn't verified with the provider. Verify it and try again.",
  oauth_failed: "Sign-in didn't complete. Please try again.",
  no_email: "Your account didn't share an email address. Try another sign-in method.",
}

const errorMessage = computed(() => {
  const code = route.query.error
  return typeof code === 'string' ? (ERROR_MESSAGES[code] ?? ERROR_MESSAGES.oauth_failed) : null
})

function signIn(provider: 'microsoft' | 'google') {
  const invite = typeof route.query.invite === 'string' ? route.query.invite : null
  startLogin(provider, invite)
}
</script>

<template>
  <main class="login">
    <!-- Brand panel -->
    <section class="brand-panel" aria-hidden="true">
      <img src="/brand/graphics/bg-motif.svg" alt="" class="brand-motif" />
      <div class="brand-content">
        <img
          v-if="orgLogo"
          :src="orgLogo"
          alt=""
          class="brand-mark brand-mark--org"
          @error="orgLogo = null"
        />
        <span
          v-else-if="orgName"
          class="brand-monogram"
          :class="{ 'brand-monogram--wide': initials(orgName).length > 2 }"
          aria-hidden="true"
          >{{ initials(orgName) }}</span
        >
        <p v-if="orgName" class="brand-eyebrow">{{ orgName }}</p>
        <h1 class="brand-tagline">Every meeting,<br />turned into action.</h1>
      </div>
    </section>

    <!-- Sign-in panel -->
    <section class="signin-panel" aria-labelledby="signin-heading">
      <div class="signin-card">
        <h2 id="signin-heading" class="signin-title">
          Sign in to {{ orgName || 'your workspace' }}
        </h2>
        <p class="signin-sub">Use your work account to continue.</p>

        <p v-if="errorMessage" class="signin-error" role="alert">{{ errorMessage }}</p>

        <div class="signin-buttons">
          <button type="button" class="provider-button" @click="signIn('microsoft')">
            <svg class="provider-logo" viewBox="0 0 21 21" aria-hidden="true">
              <rect x="1" y="1" width="9" height="9" fill="#F25022" />
              <rect x="11" y="1" width="9" height="9" fill="#7FBA00" />
              <rect x="1" y="11" width="9" height="9" fill="#00A4EF" />
              <rect x="11" y="11" width="9" height="9" fill="#FFB900" />
            </svg>
            Sign in with Microsoft
          </button>
          <button type="button" class="provider-button" @click="signIn('google')">
            <svg class="provider-logo" viewBox="0 0 48 48" aria-hidden="true">
              <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
              <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
              <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
              <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
            </svg>
            Sign in with Google
          </button>
        </div>

        <p class="signin-helper">
          {{ orgName || 'This workspace' }} is invite-only. Ask your org admin for an invitation if you
          don't have access yet.
        </p>
        <PoweredBy tone="dark" class="signin-credit" />
      </div>
    </section>
  </main>
</template>

<style scoped>
.login {
  min-height: 100vh;
  display: grid;
  grid-template-rows: auto 1fr;
}

/* Brand panel */
.brand-panel {
  position: relative;
  overflow: hidden;
  background: var(--navy-900);
  color: var(--text-on-navy);
  display: flex;
  flex-direction: column;
  justify-content: center;
  padding: var(--space-12);
}
.brand-motif {
  position: absolute;
  right: -12%;
  bottom: -14%;
  width: 62%;
  opacity: 0.06;
  pointer-events: none;
}
.brand-content {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: var(--space-5);
  max-width: var(--readable-max-width);
}
.brand-mark {
  width: 56px;
  height: auto;
}
/* A company's own logo — bound it so wide lockups don't overflow the panel.
   White tile behind it (the sidebar treatment): client marks are drawn for
   light paper, and raw on navy a dark wordmark disappears. */
.brand-mark--org {
  width: auto;
  height: 72px;
  max-width: 260px;
  object-fit: contain;
  background: var(--white);
  border-radius: var(--radius-md);
  padding: 10px 14px;
}
/* No logo yet: the org's initials on a raised navy tile */
.brand-monogram {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 56px;
  height: 56px;
  border-radius: var(--radius-md);
  background: var(--navy-700);
  border: 1px solid rgba(255, 255, 255, 0.18);
  color: var(--white);
  font-family: var(--font-display);
  font-weight: var(--fw-bold);
  font-size: var(--fs-xl);
  letter-spacing: 0.02em;
}
.brand-monogram--wide {
  font-size: var(--fs-md);
  letter-spacing: 0;
}
.signin-credit {
  align-self: flex-start;
}
.brand-eyebrow {
  font: var(--text-caption);
  font-weight: var(--fw-semibold);
  text-transform: uppercase;
  letter-spacing: var(--ls-wider);
  color: var(--neutral-300);
}
.brand-tagline {
  font-family: var(--font-display);
  font-size: var(--fs-3xl);
  font-weight: var(--fw-bold);
  line-height: var(--lh-tight);
  letter-spacing: var(--ls-tight);
  color: var(--white);
}
/* Sign-in panel */
.signin-panel {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: var(--space-8) var(--space-4);
}
.signin-card {
  width: 100%;
  max-width: 380px;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}
.signin-title {
  font: var(--text-h3);
}
.signin-sub {
  color: var(--text-muted);
}
.signin-buttons {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  margin-top: var(--space-2);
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
.provider-logo {
  width: 20px;
  height: 20px;
  flex-shrink: 0;
}
.signin-error {
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background: var(--red-100);
  color: #a12a1f;
  font: var(--text-body-sm);
}
.signin-helper {
  font: var(--text-body-sm);
  color: var(--text-muted);
}

/* Desktop: 50/50 split */
@media (min-width: 1024px) {
  .login {
    grid-template-rows: none;
    grid-template-columns: 1fr 1fr;
  }
}

/* Mobile: condensed brand strip */
@media (max-width: 1023px) {
  .brand-panel {
    justify-content: flex-start;
    padding: var(--space-6) var(--space-5);
  }
  .brand-content {
    gap: var(--space-3);
  }
  .brand-mark {
    width: 40px;
  }
  .brand-tagline {
    font-size: var(--fs-xl);
  }
}
</style>
