<script setup lang="ts">
import { AudioLines, Bot, Copy, Mic } from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'

import AppLayout from '../components/layout/AppLayout.vue'
import AppBanner from '../components/ui/AppBanner.vue'
import AppButton from '../components/ui/AppButton.vue'
import AppCard from '../components/ui/AppCard.vue'
import AppInput from '../components/ui/AppInput.vue'
import Badge from '../components/ui/Badge.vue'
import { apiDelete, apiGet, apiPost, apiPut } from '../lib/api'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toasts'

interface ReadAiIntegration {
  webhook_url: string
  has_secret: boolean
  connected_by_name: string | null
  connected_at: string | null
}

const auth = useAuthStore()
const toasts = useToastStore()

// ---- Fireflies (per-user; every member connects their own) ----
const ffHasKey = ref(false)
const ffWebhookUrl = ref('')
const ffKeyInput = ref('')
const ffSaving = ref(false)

// ---- Plaud (per-user; Zapier relay — Plaud has no webhooks of its own) ----
const plHasSecret = ref(false)
const plWebhookUrl = ref('')
// Held only until navigation — the backend never returns it again
const plGeneratedSecret = ref<string | null>(null)
const plGenerating = ref(false)
const plClearing = ref(false)

// ---- Read.ai (per-org; admins only) ----
const raWebhookUrl = ref('')
const raHasSecret = ref(false)
const raConnectedBy = ref<string | null>(null)
const raConnectedAt = ref<string | null>(null)
const raSecretInput = ref('')
const raSaving = ref(false)
const raClearing = ref(false)

const loading = ref(true)
const error = ref<string | null>(null)

const connectedLine = computed(() => {
  if (!raHasSecret.value) return ''
  const when = raConnectedAt.value
    ? new Date(raConnectedAt.value).toLocaleDateString(undefined, {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
      })
    : null
  const who = raConnectedBy.value
  if (who && when) return `Connected by ${who} on ${when}`
  if (when) return `Connected on ${when}`
  return 'Connected'
})

async function load() {
  const ffRes = await apiGet<{
    has_fireflies_key: boolean
    webhook_url: string
    has_plaud_secret: boolean
    plaud_webhook_url: string
  }>('/api/settings')
  if (!ffRes.success) {
    error.value = ffRes.error ?? 'Could not load your integrations.'
  } else if (ffRes.data) {
    ffHasKey.value = ffRes.data.has_fireflies_key
    ffWebhookUrl.value = ffRes.data.webhook_url
    plHasSecret.value = ffRes.data.has_plaud_secret
    plWebhookUrl.value = ffRes.data.plaud_webhook_url
  }

  if (auth.isAdmin) {
    const raRes = await apiGet<ReadAiIntegration>('/api/admin/integrations/readai')
    if (raRes.success && raRes.data) {
      raWebhookUrl.value = raRes.data.webhook_url
      raHasSecret.value = raRes.data.has_secret
      raConnectedBy.value = raRes.data.connected_by_name
      raConnectedAt.value = raRes.data.connected_at
    }
  }
  loading.value = false
}

async function saveFireflies() {
  if (ffKeyInput.value.trim().length < 8) return
  ffSaving.value = true
  const res = await apiPut('/api/settings/fireflies-key', { api_key: ffKeyInput.value.trim() })
  ffSaving.value = false
  if (!res.success) {
    toasts.error(res.error ?? 'Could not save your Fireflies key.')
    return
  }
  ffHasKey.value = true
  ffKeyInput.value = ''
  toasts.success('Fireflies key saved')
}

async function generatePlaudSecret() {
  plGenerating.value = true
  const res = await apiPost<{ secret: string; has_plaud_secret: boolean }>(
    '/api/settings/plaud-secret',
  )
  plGenerating.value = false
  if (!res.success || !res.data) {
    toasts.error(res.error ?? 'Could not generate a Plaud secret.')
    return
  }
  plHasSecret.value = true
  plGeneratedSecret.value = res.data.secret
  toasts.success('Plaud secret generated — copy it now, it is shown only once')
}

async function disconnectPlaud() {
  plClearing.value = true
  const res = await apiDelete('/api/settings/plaud-secret')
  plClearing.value = false
  if (!res.success) {
    toasts.error(res.error ?? 'Could not disconnect Plaud.')
    return
  }
  plHasSecret.value = false
  plGeneratedSecret.value = null
  toasts.success('Plaud disconnected')
}

async function copySecret() {
  if (!plGeneratedSecret.value) return
  try {
    await navigator.clipboard.writeText(plGeneratedSecret.value)
    toasts.success('Secret copied')
  } catch {
    toasts.error('Copy failed — select the secret and copy it manually.')
  }
}

// The free-plan path: a Code-by-Zapier step POSTs to the webhook (the premium
// Webhooks app isn't needed). URL is baked in; the secret only when it's still
// on screen — afterwards the user swaps the placeholder themselves.
const plCodeSnippet = computed(() => {
  const secret = plGeneratedSecret.value ?? 'PASTE_YOUR_SECRET_HERE'
  return [
    `const res = await fetch('${plWebhookUrl.value}', {`,
    `  method: 'POST',`,
    `  headers: {`,
    `    'Content-Type': 'application/json',`,
    `    'X-Plaud-Secret': 'REDACTED',`,
    `  },`,
    `  body: JSON.stringify(inputData),`,
    `});`,
    `if (!res.ok) throw new Error('FieldReady answered ' + res.status);`,
    `return { status: res.status };`,
  ].join('\n')
})

async function copySnippet() {
  try {
    await navigator.clipboard.writeText(plCodeSnippet.value)
    toasts.success('Code snippet copied')
  } catch {
    toasts.error('Copy failed — select the code and copy it manually.')
  }
}

async function saveReadai() {
  if (raSecretInput.value.trim().length < 8) return
  raSaving.value = true
  const res = await apiPut<ReadAiIntegration>('/api/admin/integrations/readai/secret', {
    signing_secret: raSecretInput.value.trim(),
  })
  raSaving.value = false
  if (!res.success || !res.data) {
    toasts.error(res.error ?? 'Could not save the signing secret.')
    return
  }
  raHasSecret.value = res.data.has_secret
  raConnectedBy.value = res.data.connected_by_name
  raConnectedAt.value = res.data.connected_at
  raSecretInput.value = ''
  toasts.success('Read.ai connected')
}

async function clearReadai() {
  raClearing.value = true
  const res = await apiDelete<ReadAiIntegration>('/api/admin/integrations/readai/secret')
  raClearing.value = false
  if (!res.success || !res.data) {
    toasts.error(res.error ?? 'Could not disconnect Read.ai.')
    return
  }
  raHasSecret.value = res.data.has_secret
  raConnectedBy.value = res.data.connected_by_name
  raConnectedAt.value = res.data.connected_at
  toasts.success('Read.ai disconnected')
}

async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    toasts.success('Webhook URL copied')
  } catch {
    toasts.error('Copy failed — select the URL and copy it manually.')
  }
}

onMounted(load)
</script>

<template>
  <AppLayout>
    <div class="integrations">
      <AppBanner v-if="error" tone="error">{{ error }}</AppBanner>

      <header class="page-head">
        <p class="page-eyebrow label">Integrations</p>
        <p class="page-sub">
          Connect a meeting notetaker so calls are summarized and turned into tasks automatically.
        </p>
      </header>

      <!-- Fireflies: per-user, everyone connects their own -->
      <AppCard :class="{ 'card--connected': ffHasKey }">
        <div class="card-head">
          <span class="row-ic-wrap"><Mic class="row-ic" aria-hidden="true" /></span>
          <h2 class="card-title">Fireflies</h2>
          <Badge v-if="ffHasKey" tone="success" dot>Connected</Badge>
          <Badge v-else tone="neutral">Not set</Badge>
        </div>
        <p class="muted">
          Fireflies is connected per person — this is <strong>your</strong> connection.
          Paste your Fireflies API key, then add your personal webhook URL in Fireflies.
        </p>

        <AppInput
          v-model="ffKeyInput"
          label="Fireflies API key"
          type="password"
          autocomplete="off"
          :placeholder="ffHasKey ? '•••••••• (replace)' : 'Paste your Fireflies API key'"
        />
        <div>
          <p class="field-label">Your webhook URL</p>
          <div class="url-row">
            <code class="url">{{ loading ? '…' : ffWebhookUrl }}</code>
            <AppButton variant="outline" size="sm" @click="copy(ffWebhookUrl)">
              <template #icon><Copy /></template>
              Copy
            </AppButton>
          </div>
        </div>
        <div class="save-row">
          <AppButton
            :disabled="ffSaving || ffKeyInput.trim().length < 8"
            :loading="ffSaving"
            @click="saveFireflies"
          >
            {{ ffHasKey ? 'Replace key' : 'Save key' }}
          </AppButton>
        </div>
        <ol class="steps">
          <li>Paste your Fireflies API key above and save.</li>
          <li>In Fireflies, open <strong>Integrations → + Configure</strong> (webhooks).</li>
          <li>Paste your webhook URL, add the signing secret from your admin, and subscribe to <strong>Meeting Transcribed</strong>.</li>
          <li>Send a test event — it's acknowledged automatically — then save.</li>
        </ol>
      </AppCard>

      <!-- Plaud: per-user, relayed through the user's own Zapier Zap -->
      <AppCard :class="{ 'card--connected': plHasSecret }">
        <div class="card-head">
          <span class="row-ic-wrap"><AudioLines class="row-ic" aria-hidden="true" /></span>
          <h2 class="card-title">Plaud</h2>
          <Badge v-if="plHasSecret" tone="success" dot>Connected</Badge>
          <Badge v-else tone="neutral">Not set</Badge>
        </div>
        <p class="muted">
          Bring in recordings from your Plaud recorder — site walks and in-person
          meetings. Plaud has no direct connection, so a small Zapier automation
          relays each finished transcript here. This is <strong>your</strong>
          connection; set it up once and recordings arrive automatically.
        </p>

        <div>
          <p class="field-label">Your Plaud webhook URL</p>
          <div class="url-row">
            <code class="url">{{ loading ? '…' : plWebhookUrl }}</code>
            <AppButton variant="outline" size="sm" @click="copy(plWebhookUrl)">
              <template #icon><Copy /></template>
              Copy
            </AppButton>
          </div>
        </div>

        <div v-if="plGeneratedSecret">
          <p class="field-label">Your secret — copy it now, it is shown only once</p>
          <div class="url-row">
            <code class="url">{{ plGeneratedSecret }}</code>
            <AppButton variant="outline" size="sm" @click="copySecret">
              <template #icon><Copy /></template>
              Copy
            </AppButton>
          </div>
        </div>

        <div class="save-row">
          <AppButton :loading="plGenerating" :disabled="plGenerating" @click="generatePlaudSecret">
            {{ plHasSecret ? 'Regenerate secret' : 'Generate secret' }}
          </AppButton>
          <AppButton v-if="plHasSecret" variant="ghost" :loading="plClearing" @click="disconnectPlaud">
            Disconnect
          </AppButton>
        </div>
        <p v-if="plHasSecret && !plGeneratedSecret" class="muted">
          Regenerating replaces your secret — your existing Zap stops working until
          you update its header with the new one.
        </p>

        <ol class="steps">
          <li>Click <strong>Generate secret</strong> above; copy the secret and your webhook URL.</li>
          <li>In <a href="https://zapier.com/app/zaps" target="_blank" rel="noopener">Zapier</a>, create a Zap. Trigger: <strong>Plaud → Transcripts Generated</strong> ("Transcript &amp; Summary Ready"); connect your Plaud account. Choose <strong>Markdown</strong> if asked for a format.</li>
          <li>Action: <strong>Code by Zapier → Run Javascript</strong> (free on every Zapier plan).</li>
          <li>Under <strong>Input Data</strong>, add three rows — left side typed exactly, right side picked from the Plaud trigger: <code>transcript</code> → <strong>Transcript</strong>, <code>title</code> → <strong>Title</strong>, <code>start_time</code> → <strong>Create Time</strong>. (Skip Plaud's Summary — the app writes its own.)</li>
          <li>Paste the code below into the <strong>Code</strong> box (your URL is already filled in; swap in your secret).</li>
          <li>Test the Zap — the test creates a real meeting here (that's expected) — then publish it.</li>
        </ol>

        <div>
          <p class="field-label">Code step — paste this</p>
          <div class="snippet-row">
            <pre class="snippet"><code>{{ plCodeSnippet }}</code></pre>
            <AppButton variant="outline" size="sm" @click="copySnippet">
              <template #icon><Copy /></template>
              Copy
            </AppButton>
          </div>
        </div>

        <p class="muted">
          On a <strong>paid</strong> Zapier plan you can use the
          <strong>Webhooks by Zapier → POST</strong> action instead: URL = your
          webhook URL, Payload Type = JSON, the same four Data rows, and a
          <code>X-Plaud-Secret</code> header with your secret.
        </p>
      </AppCard>

      <!-- Read.ai: per-org, admins only -->
      <AppCard v-if="auth.isAdmin" :class="{ 'card--connected': raHasSecret }">
        <div class="card-head">
          <span class="row-ic-wrap"><Bot class="row-ic" aria-hidden="true" /></span>
          <h2 class="card-title">Read.ai</h2>
          <Badge v-if="raHasSecret" tone="success" dot>Connected</Badge>
          <Badge v-else tone="neutral">Not set</Badge>
        </div>
        <p class="muted">
          Read.ai is set up once for the whole organization. In Read.ai, create a
          webhook pointing at the URL below, then paste the signing secret it
          generates here. Meetings your team hosts appear automatically.
        </p>
        <p v-if="connectedLine" class="connected-by">{{ connectedLine }}</p>

        <div>
          <p class="field-label">Organization webhook URL</p>
          <div class="url-row">
            <code class="url">{{ loading ? '…' : raWebhookUrl }}</code>
            <AppButton variant="outline" size="sm" @click="copy(raWebhookUrl)">
              <template #icon><Copy /></template>
              Copy
            </AppButton>
          </div>
        </div>

        <AppInput
          v-model="raSecretInput"
          label="Signing secret"
          type="password"
          autocomplete="off"
          :placeholder="raHasSecret ? '•••••••• (replace)' : 'Paste the signing secret from Read.ai'"
        />
        <div class="save-row">
          <AppButton
            :disabled="raSaving || raSecretInput.trim().length < 8"
            :loading="raSaving"
            @click="saveReadai"
          >
            {{ raHasSecret ? 'Replace secret' : 'Connect Read.ai' }}
          </AppButton>
          <AppButton v-if="raHasSecret" variant="ghost" :loading="raClearing" @click="clearReadai">
            Disconnect
          </AppButton>
        </div>
        <ol class="steps">
          <li>Copy the organization webhook URL above.</li>
          <li>In Read.ai, open <strong>Analytics → Integrations → Webhooks</strong> and add a webhook with that URL.</li>
          <li>Copy the signing secret Read.ai shows, paste it here, and save.</li>
          <li>The next meeting your team hosts will be summarized automatically.</li>
        </ol>
      </AppCard>
    </div>
  </AppLayout>
</template>

<style scoped>
.integrations {
  display: flex;
  flex-direction: column;
  gap: var(--space-6);
  max-width: var(--readable-max-width);
}
.muted { color: var(--text-muted); font: var(--text-body-sm); }
.page-head { display: flex; flex-direction: column; }
.page-eyebrow { margin-bottom: var(--space-2); }
.page-sub {
  font: var(--text-body);
  color: var(--text-muted);
  max-width: 52ch;
}

.card-head { display: flex; align-items: center; gap: var(--space-3); }
.card-title {
  font-family: var(--font-ui);
  font-size: var(--fs-lg);
  font-weight: var(--fw-bold);
  letter-spacing: var(--ls-snug);
  margin-right: auto;
}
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
.integrations :deep(.card--connected) {
  border-left: 4px solid var(--green-500);
}
.connected-by { font: var(--text-body-sm); color: var(--text-strong); font-weight: var(--fw-medium); }

.integrations :deep(.card) { display: flex; flex-direction: column; gap: var(--space-4); }

.field-label {
  font: var(--text-caption);
  font-weight: var(--fw-semibold);
  color: var(--text-strong);
  margin-bottom: var(--space-2);
}

.save-row { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; }

.url-row { display: flex; gap: var(--space-2); align-items: stretch; }
.url {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  padding: 0 var(--space-3);
  background: var(--surface-sunken);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  font-family: var(--font-mono);
  font-size: var(--fs-sm);
  color: var(--text-body);
  overflow-x: auto;
  white-space: nowrap;
}

.steps {
  margin: 0;
  padding-left: var(--space-5);
  color: var(--text-muted);
  font: var(--text-body-sm);
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.snippet-row { display: flex; gap: var(--space-2); align-items: flex-start; }
.snippet {
  flex: 1;
  min-width: 0;
  margin: 0;
  padding: var(--space-3);
  background: var(--surface-sunken);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  line-height: 1.55;
  color: var(--text-body);
  overflow-x: auto;
}
</style>
