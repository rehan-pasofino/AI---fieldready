<script setup lang="ts">
import { Building, Building2, ChevronDown, CircleCheck, Copy, Search } from 'lucide-vue-next'
import { computed, onMounted, reactive, ref, watch } from 'vue'

import AppButton from '../components/ui/AppButton.vue'
import AppCard from '../components/ui/AppCard.vue'
import AppInput from '../components/ui/AppInput.vue'
import AppLogo from '../components/ui/AppLogo.vue'
import Badge from '../components/ui/Badge.vue'
import Dialog from '../components/ui/Dialog.vue'
import EmptyState from '../components/ui/EmptyState.vue'
import WhiteLabelPreview from '../components/ui/WhiteLabelPreview.vue'
import UserMenu from '../components/layout/UserMenu.vue'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toasts'
import { apiDelete, apiGet, apiPatch, apiPost, apiUpload } from '../lib/api'

type Feature = 'sop' | 'meetings'
const FEATURES: Feature[] = ['sop', 'meetings']
const FEATURE_LABELS: Record<Feature, string> = {
  sop: 'SOP Assistant',
  meetings: 'Meeting Intelligence',
}

interface OrgSummary {
  id: string
  name: string
  slug: string
  plan: string
  member_count: number
  has_sop_key: boolean
  has_meetings_key: boolean
  is_active: boolean
  logo: string | null
  has_logo_file: boolean
  wcr_enabled: boolean
  sop_generator_enabled: boolean
  sender_email: string | null
}
interface CreatedOrg {
  org: OrgSummary
  invite_url: string
  invite_email: string
}

// Tenant subdomain suffix shown next to a slug, derived from the app host
// (prod: app.aicgbuilds.com → ".app.aicgbuilds.com"; dev falls back to the current host).
const TENANT_SUFFIX = `.${
  import.meta.env.VITE_APP_ORIGIN
    ? new URL(import.meta.env.VITE_APP_ORIGIN).host
    : window.location.host
}`

const auth = useAuthStore()
const toasts = useToastStore()
const orgs = ref<OrgSummary[]>([])
const loading = ref(true)
const loadingMore = ref(false)
const total = ref(0)
const search = ref('')
const PAGE_SIZE = 20
const hasMore = computed(() => orgs.value.length < total.value)
const submitting = ref(false)
const formError = ref<string | null>(null)
const lastCreated = ref<CreatedOrg | null>(null)
const copied = ref(false)

const form = reactive({
  name: '',
  slug: '',
  admin_email: '',
  anthropic_api_key_sop: '',
  anthropic_api_key_meetings: '',
  logo_url: '',
})

// Per-row management state
const ownOrgId = computed(() => auth.user?.org.id)
// One org's controls open at a time — the collapsed row is a scannable summary
const expandedOrgId = ref<string | null>(null)
function toggleExpand(org: OrgSummary) {
  expandedOrgId.value = expandedOrgId.value === org.id ? null : org.id
}
const keyEdit = ref<{ orgId: string; feature: Feature } | null>(null)
const keyInput = ref('')
// Per-row logo control
const logoEditId = ref<string | null>(null)
const logoUrlInput = ref('')
const logoFileInput = ref<HTMLInputElement | null>(null)
const busyId = ref<string | null>(null)

// Destructive-delete confirmation modal. Open state derives from the target org.
const dialogOrg = ref<OrgSummary | null>(null)
const deleteDialogOpen = computed({
  get: () => dialogOrg.value !== null,
  set: (open: boolean) => {
    if (!open) dialogOrg.value = null
  },
})

async function loadPage(reset: boolean) {
  if (reset) loading.value = true
  else loadingMore.value = true
  const offset = reset ? 0 : orgs.value.length
  const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) })
  if (search.value.trim()) params.set('q', search.value.trim())
  const res = await apiGet<OrgSummary[]>(`/api/superadmin/orgs?${params.toString()}`)
  if (res.success) {
    const page = res.data ?? []
    orgs.value = reset ? page : [...orgs.value, ...page]
    total.value = res.meta?.total ?? orgs.value.length
  } else if (reset) {
    toasts.error(res.error ?? 'Could not load organizations.')
  }
  loading.value = false
  loadingMore.value = false
}

// Debounced server-side search — the client can't filter pages it hasn't loaded.
let searchTimer: ReturnType<typeof setTimeout> | undefined
watch(search, () => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => loadPage(true), 300)
})

function openKeyForm(org: OrgSummary, feature: Feature) {
  keyEdit.value = { orgId: org.id, feature }
  keyInput.value = ''
}
function isKeyFormOpen(org: OrgSummary, feature: Feature): boolean {
  return keyEdit.value?.orgId === org.id && keyEdit.value.feature === feature
}
function hasKey(org: OrgSummary, feature: Feature): boolean {
  return feature === 'sop' ? org.has_sop_key : org.has_meetings_key
}

// ---- per-org logo (white-label) ----
function openLogo(org: OrgSummary) {
  logoEditId.value = logoEditId.value === org.id ? null : org.id
  logoUrlInput.value = ''
}
async function uploadOrgLogo(org: OrgSummary, file: File) {
  busyId.value = org.id
  const fd = new FormData()
  fd.append('file', file)
  const res = await apiUpload<OrgSummary>(`/api/superadmin/orgs/${org.id}/logo`, fd)
  busyId.value = null
  if (!res.success) {
    toasts.error(res.error ?? 'Could not upload the logo.')
    return
  }
  toasts.success(`Logo updated for ${org.name}`)
  logoEditId.value = null
  await loadPage(true)
}
function triggerLogoUpload() {
  logoFileInput.value?.click()
}
function onLogoFilePicked(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  const org = orgs.value.find((o) => o.id === logoEditId.value)
  if (file && org) uploadOrgLogo(org, file)
  input.value = ''
}
async function saveLogoUrl(org: OrgSummary) {
  busyId.value = org.id
  const res = await apiPatch<OrgSummary>(`/api/superadmin/orgs/${org.id}/logo-url`, {
    logo_url: logoUrlInput.value.trim() || null,
  })
  busyId.value = null
  if (!res.success) {
    toasts.error(res.error ?? 'Could not update the logo URL.')
    return
  }
  toasts.success(`Logo URL updated for ${org.name}`)
  logoEditId.value = null
  await loadPage(true)
}
async function removeOrgLogo(org: OrgSummary) {
  busyId.value = org.id
  const res = await apiDelete<OrgSummary>(`/api/superadmin/orgs/${org.id}/logo`)
  busyId.value = null
  if (!res.success) {
    toasts.error(res.error ?? 'Could not remove the logo.')
    return
  }
  toasts.info(`Uploaded logo removed for ${org.name}`)
  await loadPage(true)
}
async function saveKey(org: OrgSummary, feature: Feature) {
  busyId.value = org.id
  const res = await apiPatch<OrgSummary>(`/api/superadmin/orgs/${org.id}/anthropic-key`, {
    feature,
    anthropic_api_key: keyInput.value.trim() || null,
  })
  busyId.value = null
  if (!res.success) {
    toasts.error(res.error ?? 'Could not update the key.')
    return
  }
  const label = FEATURE_LABELS[feature]
  toasts.success(
    keyInput.value.trim()
      ? `${label} key updated for ${org.name}`
      : `${label} key cleared for ${org.name}`,
  )
  keyEdit.value = null
  await loadPage(true)
}

async function toggleWcr(org: OrgSummary) {
  busyId.value = org.id
  const res = await apiPatch<OrgSummary>(`/api/superadmin/orgs/${org.id}/wcr`, {
    enabled: !org.wcr_enabled,
  })
  busyId.value = null
  if (!res.success) {
    toasts.error(res.error ?? 'Could not update Client Reports.')
    return
  }
  toasts.success(
    `Client Reports ${org.wcr_enabled ? 'disabled' : 'enabled'} for ${org.name}`,
  )
  await loadPage(true)
}

// Per-org sender email — the address must be a registered Gmail alias of the
// platform sending account (runbook), or Gmail silently rewrites the header.
const senderEdit = ref<string | null>(null)
const senderInput = ref('')
function openSenderForm(org: OrgSummary) {
  senderEdit.value = org.id
  senderInput.value = org.sender_email ?? ''
}
async function saveSenderEmail(org: OrgSummary) {
  busyId.value = org.id
  const res = await apiPatch<OrgSummary>(`/api/superadmin/orgs/${org.id}/sender-email`, {
    sender_email: senderInput.value.trim(),
  })
  busyId.value = null
  if (!res.success) {
    toasts.error(res.error ?? 'Could not update the sender email.')
    return
  }
  toasts.success(`Sender email updated for ${org.name}`)
  senderEdit.value = null
  await loadPage(true)
}

async function toggleSopGenerator(org: OrgSummary) {
  busyId.value = org.id
  const res = await apiPatch<OrgSummary>(`/api/superadmin/orgs/${org.id}/sop-generator`, {
    enabled: !org.sop_generator_enabled,
  })
  busyId.value = null
  if (!res.success) {
    toasts.error(res.error ?? 'Could not update the SOP Generator.')
    return
  }
  toasts.success(
    `SOP Generator ${org.sop_generator_enabled ? 'disabled' : 'enabled'} for ${org.name}`,
  )
  await loadPage(true)
}

async function setActive(org: OrgSummary, active: boolean) {
  busyId.value = org.id
  const action = active ? 'reactivate' : 'deactivate'
  const res = await apiPost(`/api/superadmin/orgs/${org.id}/${action}`)
  busyId.value = null
  if (!res.success) {
    toasts.error(res.error ?? `Could not ${action} the organization.`)
    return
  }
  toasts.success(active ? `${org.name} reactivated` : `${org.name} suspended`)
  await loadPage(true)
}

async function deleteOrg(org: OrgSummary) {
  busyId.value = org.id
  const res = await apiDelete(`/api/superadmin/orgs/${org.id}`)
  busyId.value = null
  dialogOrg.value = null
  if (!res.success) {
    toasts.error(res.error ?? 'Could not delete the organization.')
    return
  }
  toasts.info(`${org.name} permanently deleted`)
  await loadPage(true)
}
async function submit() {
  submitting.value = true
  formError.value = null
  const res = await apiPost<CreatedOrg>('/api/superadmin/orgs', {
    name: form.name,
    slug: form.slug,
    admin_email: form.admin_email,
    anthropic_api_key_sop: form.anthropic_api_key_sop || null,
    anthropic_api_key_meetings: form.anthropic_api_key_meetings || null,
    logo_url: form.logo_url || null,
  })
  submitting.value = false
  if (!res.success || !res.data) {
    formError.value = res.error ?? 'Could not create the organization.'
    return
  }
  lastCreated.value = res.data
  toasts.success(`${res.data.org.name} created`)
  form.name = form.slug = form.admin_email = ''
  form.anthropic_api_key_sop = form.anthropic_api_key_meetings = ''
  form.logo_url = ''
  await loadPage(true)
}
async function copyInvite() {
  if (!lastCreated.value) return
  const link = new URL(lastCreated.value.invite_url, window.location.origin).toString()
  await navigator.clipboard.writeText(link)
  toasts.success('Invite link copied')
  copied.value = true
  setTimeout(() => (copied.value = false), 2000)
}

// ---- operator tools: mint a user's Plaud secret on their behalf ----
interface MintedSecret {
  secret: string
  webhook_url: string
  user_name: string
  org_name: string
}
const mintEmail = ref('')
const minting = ref(false)
const minted = ref<MintedSecret | null>(null)

async function mintPlaudSecret() {
  minting.value = true
  const res = await apiPost<MintedSecret>('/api/superadmin/users/plaud-secret', {
    email: mintEmail.value.trim(),
  })
  minting.value = false
  if (!res.success || !res.data) {
    toasts.error(res.error ?? 'Could not mint the secret.')
    return
  }
  minted.value = res.data
  toasts.success(`Plaud secret minted for ${res.data.user_name}`)
}

// Same shape as the self-serve Integrations snippet, filled with the minted
// user's URL + secret so the operator can paste it straight into their Zap.
const mintedSnippet = computed(() => {
  if (!minted.value) return ''
  return [
    `const res = await fetch('${minted.value.webhook_url}', {`,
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

async function copyText(text: string, message: string) {
  try {
    await navigator.clipboard.writeText(text)
    toasts.success(message)
  } catch {
    toasts.error('Copy failed — select it and copy manually.')
  }
}
function onNameInput() {
  if (!form.slug) {
    form.slug = form.name
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 40)
  }
}
interface IngestJobRow {
  id: string
  provider: string
  external_id: string | null
  status: string
  attempts: number
  last_error: string | null
  org_name: string | null
  created_at: string
  next_attempt_at: string | null
}

const ingestJobs = ref<IngestJobRow[]>([])

async function loadIngestJobs() {
  const res = await apiGet<IngestJobRow[]>('/api/superadmin/ingest-jobs')
  if (res.success && res.data) ingestJobs.value = res.data
}

async function retryIngestJob(job: IngestJobRow) {
  const res = await apiPost(`/api/superadmin/ingest-jobs/${job.id}/retry`)
  if (res.success) {
    toasts.success('Retry started — check back in a minute')
    setTimeout(loadIngestJobs, 4000)
  } else {
    toasts.error(res.error ?? 'Could not retry the job')
  }
}

onMounted(() => {
  loadPage(true)
  loadIngestJobs()
})
</script>

<template>
  <div class="superadmin">
    <!-- Opaque strip behind the iOS status bar so scrolled content vanishes cleanly -->
    <div class="sa-statusbar" aria-hidden="true"></div>
    <div class="sa-watermark" aria-hidden="true">
      <img src="/brand/graphics/bg-motif-navy.svg" alt="" />
    </div>
    <header class="sa-header">
      <div class="sa-brand">
        <AppLogo mark="orange" tone="dark" platform />
        <p class="label sa-tag">Platform</p>
      </div>
      <UserMenu />
    </header>

    <header class="sa-page-head">
      <h1 class="page-eyebrow label">Organizations</h1>
      <p class="page-sub">
        Create client organizations, then manage their features, keys, branding, and lifecycle.
      </p>
    </header>

    <div class="sa-grid">
      <AppCard>
        <h2 class="sa-card-title">
          <Building2 class="title-ic" aria-hidden="true" />
          Create organization
        </h2>
        <form class="sa-form" @submit.prevent="submit">
          <AppInput
            v-model="form.name"
            label="Organization name"
            placeholder="Acme Construction"
            required
            @update:model-value="onNameInput"
          />
          <div class="slug-field">
            <AppInput v-model="form.slug" label="Subdomain" placeholder="acme" required />
            <span class="slug-suffix">{{ TENANT_SUFFIX }}</span>
          </div>
          <AppInput
            v-model="form.admin_email"
            label="Initial admin email"
            type="email"
            placeholder="user@example.com"
            required
          />
          <AppInput
            v-model="form.anthropic_api_key_sop"
            label="SOP Assistant Anthropic key"
            type="password"
            autocomplete="off"
            placeholder="sk-ant-…"
            hint="Optional — the SOP Assistant stays off until its key is set."
          />
          <AppInput
            v-model="form.anthropic_api_key_meetings"
            label="Meeting Intelligence Anthropic key"
            type="password"
            autocomplete="off"
            placeholder="sk-ant-…"
            hint="Optional — Meeting Intelligence stays off until its key is set. Independent of the SOP key."
          />
          <AppInput
            v-model="form.logo_url"
            label="Logo URL"
            type="url"
            placeholder="https://…/logo.png"
            hint="Optional white-label logo. You can also upload a file per org below after creating."
          />

          <p v-if="formError" class="form-error" role="alert">{{ formError }}</p>

          <AppButton type="submit" :loading="submitting" :disabled="submitting">
            Create organization
          </AppButton>
        </form>

        <div v-if="lastCreated" class="invite-result">
          <p class="invite-result-title">
            <CircleCheck class="invite-check" aria-hidden="true" />
            {{ lastCreated.org.name }} created
          </p>
          <p class="invite-result-sub">
            We emailed an invite to {{ lastCreated.invite_email }} (org admin). You can also
            share this link:
          </p>
          <div class="invite-link-row">
            <code class="invite-link">{{ lastCreated.invite_url }}</code>
            <AppButton variant="outline" size="sm" @click="copyInvite">
              <template #icon><Copy /></template>
              {{ copied ? 'Copied' : 'Copy' }}
            </AppButton>
          </div>
        </div>
      </AppCard>

      <AppCard v-if="ingestJobs.length">
        <h2 class="sa-card-title">
          <Building2 class="title-ic" aria-hidden="true" />
          Meeting ingest problems
          <Badge tone="warning" size="sm">{{ ingestJobs.length }}</Badge>
        </h2>
        <p class="ingest-sub">
          Deliveries that are retrying, stuck, or dead. Retries run automatically
          every 15 minutes; the daily sweep also picks up meetings whose webhook
          never arrived.
        </p>
        <div v-for="j in ingestJobs" :key="j.id" class="ingest-row">
          <div class="ingest-main">
            <span class="ingest-id">{{ j.provider }} · {{ j.external_id || '—' }}</span>
            <span class="ingest-meta">
              {{ j.org_name || 'unknown recipient' }} · {{ j.status }}
              · attempt {{ j.attempts }}
            </span>
            <span v-if="j.last_error" class="ingest-err">{{ j.last_error }}</span>
          </div>
          <AppButton
            v-if="j.org_name"
            variant="ghost" size="sm"
            @click="retryIngestJob(j)"
          >Retry now</AppButton>
        </div>
      </AppCard>

      <AppCard>
        <div class="sa-list-head">
          <h2 class="sa-card-title">
            <Building class="title-ic" aria-hidden="true" />
            All organizations
            <Badge tone="neutral" size="sm">{{ total }}</Badge>
          </h2>
          <AppInput
            v-model="search"
            class="org-search"
            type="search"
            placeholder="Search organizations…"
          >
            <template #leading><Search /></template>
          </AppInput>
        </div>
        <p v-if="loading" class="muted">Loading…</p>
        <EmptyState
          v-else-if="orgs.length === 0"
          :title="search.trim() ? 'No matches' : 'No organizations yet'"
          compact
        >
          {{
            search.trim()
              ? `No organizations match “${search.trim()}”.`
              : 'Create your first client org with the form on the left.'
          }}
        </EmptyState>
        <ul v-else class="org-list">
          <li v-for="org in orgs" :key="org.id" class="org-row" :class="{ 'org-row--suspended': !org.is_active }">
            <!-- Collapsed summary — one scannable line per org -->
            <button
              type="button"
              class="org-head"
              :aria-expanded="expandedOrgId === org.id"
              @click="toggleExpand(org)"
            >
              <div class="org-top">
                <div class="org-main">
                  <span class="org-name">{{ org.name }}</span>
                  <span class="org-slug">{{ org.slug }}{{ TENANT_SUFFIX }}</span>
                </div>
                <div class="org-meta">
                  <span class="org-count">{{ org.member_count }} member{{ org.member_count === 1 ? '' : 's' }}</span>
                  <span class="org-strip">
                    <Badge :tone="org.has_sop_key ? 'success' : 'neutral'" size="sm">SOP</Badge>
                    <Badge :tone="org.has_meetings_key ? 'success' : 'neutral'" size="sm">MI</Badge>
                    <Badge :tone="org.wcr_enabled ? 'success' : 'neutral'" size="sm">WCR</Badge>
                    <Badge :tone="org.sop_generator_enabled ? 'success' : 'neutral'" size="sm">Gen</Badge>
                    <Badge :tone="org.logo ? 'success' : 'neutral'" size="sm">Logo</Badge>
                  </span>
                  <Badge v-if="!org.is_active" tone="danger">Suspended</Badge>
                  <ChevronDown
                    class="org-chevron"
                    :class="{ 'org-chevron--open': expandedOrgId === org.id }"
                    aria-hidden="true"
                  />
                </div>
              </div>
            </button>

            <div v-if="expandedOrgId === org.id" class="org-panel">
            <!-- Per-feature Anthropic keys — available for every org, including the operator's own -->
            <div class="org-keys">
              <div v-for="feature in FEATURES" :key="feature" class="org-key">
                <div class="org-key-head">
                  <span class="org-key-label">{{ FEATURE_LABELS[feature] }}</span>
                  <Badge :tone="hasKey(org, feature) ? 'success' : 'warning'">
                    {{ hasKey(org, feature) ? 'Enabled' : 'No key' }}
                  </Badge>
                  <AppButton variant="outline" size="sm" @click="openKeyForm(org, feature)">
                    {{ hasKey(org, feature) ? 'Rotate' : 'Set key' }}
                  </AppButton>
                </div>
                <div v-if="isKeyFormOpen(org, feature)" class="org-keyform">
                  <AppInput
                    v-model="keyInput"
                    type="password"
                    autocomplete="off"
                    placeholder="sk-ant-… (leave blank to clear)"
                  />
                  <div class="org-keyform-actions">
                    <AppButton size="sm" :loading="busyId === org.id" @click="saveKey(org, feature)">Save</AppButton>
                    <AppButton variant="ghost" size="sm" @click="keyEdit = null">Cancel</AppButton>
                  </div>
                </div>
              </div>
            </div>

            <!-- Weekly Client Reports — per-org opt-in (no AI key involved) -->
            <div class="org-keys org-wcr">
              <div class="org-key">
                <div class="org-key-head">
                  <span class="org-key-label">Client Reports (WCR)</span>
                  <Badge :tone="org.wcr_enabled ? 'success' : 'neutral'">
                    {{ org.wcr_enabled ? 'Enabled' : 'Off' }}
                  </Badge>
                  <AppButton
                    variant="outline"
                    size="sm"
                    :loading="busyId === org.id"
                    @click="toggleWcr(org)"
                  >
                    {{ org.wcr_enabled ? 'Disable' : 'Enable' }}
                  </AppButton>
                </div>
              </div>
              <!-- Per-org sender email (Gmail alias must exist — runbook) -->
              <div class="org-key">
                <div class="org-key-head">
                  <span class="org-key-label">Sender email</span>
                  <Badge :tone="org.sender_email ? 'success' : 'neutral'">
                    {{ org.sender_email || 'Platform default' }}
                  </Badge>
                  <AppButton variant="outline" size="sm" @click="openSenderForm(org)">
                    {{ org.sender_email ? 'Change' : 'Set' }}
                  </AppButton>
                </div>
                <div v-if="senderEdit === org.id" class="org-keyform">
                  <AppInput
                    v-model="senderInput"
                    type="email"
                    autocomplete="off"
                    placeholder="user@example.com (blank = platform default)"
                  />
                  <div class="org-keyform-actions">
                    <AppButton size="sm" :loading="busyId === org.id" @click="saveSenderEmail(org)">Save</AppButton>
                    <AppButton variant="ghost" size="sm" @click="senderEdit = null">Cancel</AppButton>
                  </div>
                </div>
              </div>
              <!-- SOP Generator — per-org opt-in (bills the org's SOP key) -->
              <div class="org-key">
                <div class="org-key-head">
                  <span class="org-key-label">SOP Generator</span>
                  <Badge :tone="org.sop_generator_enabled ? 'success' : 'neutral'">
                    {{ org.sop_generator_enabled ? 'Enabled' : 'Off' }}
                  </Badge>
                  <AppButton
                    variant="outline"
                    size="sm"
                    :loading="busyId === org.id"
                    @click="toggleSopGenerator(org)"
                  >
                    {{ org.sop_generator_enabled ? 'Disable' : 'Enable' }}
                  </AppButton>
                </div>
              </div>
            </div>

            <!-- White-label logo — superadmin can set any org's logo (upload or URL) -->
            <div class="org-logo">
              <div class="org-logo-head">
                <span class="org-key-label">Logo</span>
                <img v-if="org.logo" :src="org.logo" alt="" class="org-logo-thumb" />
                <Badge :tone="org.logo ? 'success' : 'warning'">{{ org.logo ? 'Set' : 'None' }}</Badge>
                <AppButton variant="outline" size="sm" @click="openLogo(org)">
                  {{ org.logo ? 'Change' : 'Set logo' }}
                </AppButton>
              </div>
              <div v-if="logoEditId === org.id" class="org-keyform">
                <div
                  class="org-logo-drop"
                  role="button"
                  tabindex="0"
                  @click="triggerLogoUpload"
                  @keydown.enter.prevent="triggerLogoUpload"
                  @dragover.prevent
                  @drop.prevent="(e: DragEvent) => e.dataTransfer?.files?.[0] && uploadOrgLogo(org, e.dataTransfer.files[0])"
                >
                  Drop an image or browse · PNG/JPG/WEBP/SVG · ≤2 MB
                </div>
                <AppInput v-model="logoUrlInput" type="url" placeholder="…or paste a logo URL" />
                <div class="org-keyform-actions">
                  <AppButton size="sm" :loading="busyId === org.id" @click="saveLogoUrl(org)">Save URL</AppButton>
                  <AppButton
                    v-if="org.has_logo_file"
                    variant="ghost"
                    size="sm"
                    :loading="busyId === org.id"
                    @click="removeOrgLogo(org)"
                  >
                    Remove upload
                  </AppButton>
                  <AppButton variant="ghost" size="sm" @click="logoEditId = null">Cancel</AppButton>
                </div>
                <WhiteLabelPreview :logo="logoUrlInput.trim() || org.logo" :org-name="org.name" />
              </div>
            </div>

            <!-- Lifecycle actions — hidden on the superadmin's own org (can't
                 suspend/delete yourself); confined to the expanded panel so at
                 most one org's destructive buttons are ever on screen -->
            <div v-if="org.id !== ownOrgId" class="org-danger">
              <p class="label org-danger-label">Lifecycle</p>
              <div class="org-actions">
                <AppButton
                  v-if="org.is_active"
                  variant="outline"
                  size="sm"
                  :loading="busyId === org.id"
                  @click="setActive(org, false)"
                >
                  Deactivate
                </AppButton>
                <template v-else>
                  <AppButton
                    variant="outline"
                    size="sm"
                    :loading="busyId === org.id"
                    @click="setActive(org, true)"
                  >
                    Reactivate
                  </AppButton>
                  <AppButton variant="danger" size="sm" @click="dialogOrg = org">
                    Delete permanently
                  </AppButton>
                </template>
              </div>
            </div>
            </div>
          </li>
        </ul>
        <div v-if="hasMore" class="load-more">
          <AppButton variant="outline" size="sm" :loading="loadingMore" @click="loadPage(false)">
            Load more
          </AppButton>
          <p class="load-more-count">Showing {{ orgs.length }} of {{ total }}</p>
        </div>
      </AppCard>

      <!-- Operator tools: white-glove setup actions done on a user's behalf -->
      <AppCard>
        <h2 class="sa-card-title">Operator tools</h2>
        <p class="muted">
          Mint a user's <strong>Plaud webhook secret</strong> on their behalf —
          for hands-on onboarding where you configure their Zapier/Plaud yourself.
          The user must have accepted their invite (signed in once) first.
          Regenerating replaces any existing secret.
        </p>
        <div class="mint-row">
          <AppInput
            v-model="mintEmail"
            label="User's sign-in email"
            type="email"
            placeholder="user@example.com"
          />
          <AppButton
            :loading="minting"
            :disabled="minting || !mintEmail.includes('@')"
            @click="mintPlaudSecret"
          >
            Mint Plaud secret
          </AppButton>
        </div>
        <div v-if="minted" class="mint-result">
          <p class="muted">
            For <strong>{{ minted.user_name }}</strong> ({{ minted.org_name }}) —
            shown only once, copy both now:
          </p>
          <p class="mint-label">Webhook URL</p>
          <div class="mint-code-row">
            <code class="mint-code">{{ minted.webhook_url }}</code>
            <AppButton variant="outline" size="sm" @click="copyText(minted.webhook_url, 'URL copied')">
              <template #icon><Copy /></template>
              Copy
            </AppButton>
          </div>
          <p class="mint-label">Secret (X-Plaud-Secret header)</p>
          <div class="mint-code-row">
            <code class="mint-code">{{ minted.secret }}</code>
            <AppButton variant="outline" size="sm" @click="copyText(minted.secret, 'Secret copied')">
              <template #icon><Copy /></template>
              Copy
            </AppButton>
          </div>
          <p class="mint-label">Code step — paste into their Zap (URL + secret already filled)</p>
          <div class="mint-code-row">
            <pre class="mint-code mint-snippet"><code>{{ mintedSnippet }}</code></pre>
            <AppButton variant="outline" size="sm" @click="copyText(mintedSnippet, 'Code snippet copied')">
              <template #icon><Copy /></template>
              Copy
            </AppButton>
          </div>
        </div>
      </AppCard>
    </div>

    <!-- Single hidden file input shared by the open logo panel (only one opens at a time) -->
    <input
      ref="logoFileInput"
      type="file"
      accept=".png,.jpg,.jpeg,.webp,.svg,image/*"
      class="logo-file-input"
      @change="onLogoFilePicked"
    />

    <Dialog
      v-model:open="deleteDialogOpen"
      :title="dialogOrg ? `Delete ${dialogOrg.name}?` : ''"
      description="This action cannot be undone."
    >
      <p>
        All members, meetings, action items, and notifications for this organization will be
        permanently erased.
      </p>
      <template #footer>
        <AppButton variant="ghost" @click="dialogOrg = null">Cancel</AppButton>
        <AppButton
          variant="danger"
          :loading="dialogOrg ? busyId === dialogOrg.id : false"
          @click="dialogOrg && deleteOrg(dialogOrg)"
        >
          Erase all data
        </AppButton>
      </template>
    </Dialog>
  </div>
</template>

<style scoped>
.superadmin {
  min-height: 100vh;
  max-width: var(--content-max-width);
  margin: 0 auto;
  /* Top padding clears the iOS status bar (env = 0 on desktop / non-notch) */
  padding: calc(var(--space-8) + env(safe-area-inset-top, 0px)) var(--space-6) var(--space-8);
  display: flex;
  flex-direction: column;
  gap: var(--space-6);
}

/* Opaque cover over the status-bar inset so scrolled content disappears cleanly
   behind it (above content, below modals/toasts). */
.sa-statusbar {
  position: fixed;
  inset: 0 0 auto 0;
  height: env(safe-area-inset-top, 0px);
  background: var(--surface-app);
  z-index: var(--z-sticky);
}

/* Dim navy logo watermark, corner-bled behind the platform content */
.sa-watermark {
  position: fixed;
  right: 0;
  bottom: 0;
  width: 560px;
  height: 480px;
  overflow: hidden;
  z-index: -1;
  pointer-events: none;
}
.sa-watermark img {
  position: absolute;
  right: -60px;
  bottom: -80px;
  width: 560px;
  opacity: 0.06;
}

.sa-header { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); flex-wrap: wrap; }
.sa-brand { display: flex; align-items: center; gap: var(--space-4); }
.sa-tag { color: var(--text-muted); }
.sa-page-head { display: flex; flex-direction: column; }
.page-eyebrow { margin-bottom: var(--space-2); }
.page-sub {
  font: var(--text-body);
  color: var(--text-muted);
  max-width: 60ch;
}

.sa-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: var(--space-6);
  align-items: start;
}
.superadmin :deep(.card) { display: flex; flex-direction: column; gap: var(--space-4); }
.sa-card-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-family: var(--font-ui);
  font-size: var(--fs-lg);
  font-weight: var(--fw-bold);
  letter-spacing: var(--ls-snug);
}
.title-ic { width: 18px; height: 18px; color: var(--navy-700); }
.sa-list-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}
.org-search { flex: 1; min-width: 0; max-width: 20rem; }

.sa-form { display: flex; flex-direction: column; gap: var(--space-4); }
.slug-field { display: flex; align-items: flex-end; gap: var(--space-2); }
.slug-field > :deep(.field) { flex: 1; min-width: 0; }
.slug-suffix { color: var(--text-muted); font-size: var(--fs-sm); white-space: nowrap; padding-bottom: 12px; }

.form-error {
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background: var(--red-100);
  color: #a12a1f;
  font: var(--text-body-sm);
}

.invite-result {
  margin-top: var(--space-2);
  padding: var(--space-4);
  border: 1px solid var(--green-100);
  border-radius: var(--radius-md);
  background: var(--green-100);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.invite-result-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-family: var(--font-display);
  font-weight: var(--fw-semibold);
  color: #146c44;
}
.invite-check { width: 20px; height: 20px; }
.invite-result-sub { font: var(--text-body-sm); color: var(--text-body); }
.invite-link-row { display: flex; gap: var(--space-2); align-items: stretch; }
.invite-link {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  padding: 0 var(--space-3);
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  font-family: var(--font-mono);
  font-size: var(--fs-sm);
  overflow-x: auto;
  white-space: nowrap;
}

.muted { color: var(--text-muted); }

/* Operator tools (mint-on-behalf) */
.mint-row { display: flex; gap: var(--space-3); align-items: flex-end; flex-wrap: wrap; }
.mint-row :deep(.input-wrap) { flex: 1; min-width: 240px; }
.mint-result { display: flex; flex-direction: column; gap: var(--space-2); }
.mint-label {
  font: var(--text-caption);
  font-weight: var(--fw-semibold);
  color: var(--text-strong);
  margin-top: var(--space-2);
}
.mint-code-row { display: flex; gap: var(--space-2); align-items: flex-start; }
.mint-snippet { white-space: pre; display: block; line-height: 1.55; font-size: var(--fs-xs); margin: 0; }
.mint-code {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  padding: var(--space-2) var(--space-3);
  background: var(--surface-sunken);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  font-family: var(--font-mono);
  font-size: var(--fs-sm);
  overflow-x: auto;
  white-space: nowrap;
}
.org-list { list-style: none; padding: 0; display: flex; flex-direction: column; }
.org-row {
  display: flex;
  flex-direction: column;
  border-bottom: 1px solid var(--border-subtle);
}
.org-row:last-child { border-bottom: none; }
.org-row--suspended .org-main,
.org-row--suspended .org-count { opacity: 0.55; }

/* The whole collapsed summary is the expand/collapse trigger */
.org-head {
  border: none;
  background: none;
  padding: var(--space-4) 0;
  text-align: left;
  cursor: pointer;
  width: 100%;
  font: inherit;
  color: inherit;
  border-radius: var(--radius-sm);
}
.org-head:hover .org-name { color: var(--orange-600, var(--orange-500)); }
.org-head:focus-visible {
  outline: none;
  box-shadow: 0 0 0 3px var(--ring-color, rgba(231, 71, 21, 0.28));
}
.org-strip { display: inline-flex; gap: var(--space-1); }
.org-chevron {
  width: 18px;
  height: 18px;
  color: var(--text-muted);
  flex: none;
  transition: transform var(--dur-fast) var(--ease-standard);
}
.org-chevron--open { transform: rotate(180deg); }

.org-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: 0 0 var(--space-4);
}

.org-danger {
  border-top: 1px solid var(--border-subtle);
  padding-top: var(--space-3);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.org-danger-label { color: var(--text-muted); }

.org-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
}
.org-actions { display: flex; flex-wrap: wrap; gap: var(--space-2); }
.org-keys { display: flex; flex-direction: column; gap: var(--space-2); }
.org-key { display: flex; flex-direction: column; gap: var(--space-2); }
.org-key-head {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
}
.org-key-label {
  font: var(--text-body-sm);
  color: var(--text-strong);
  font-weight: var(--fw-medium);
  min-width: 9.5rem;
}
.org-logo { display: flex; flex-direction: column; gap: var(--space-2); }
.org-logo-head { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; }
.org-logo-thumb { height: 24px; max-width: 110px; object-fit: contain; }
.org-logo-drop {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 56px;
  padding: var(--space-3);
  border: 1.5px dashed var(--border-default);
  border-radius: var(--radius-md);
  color: var(--text-muted);
  font: var(--text-body-sm);
  text-align: center;
  cursor: pointer;
  transition: border-color var(--dur-fast) var(--ease-standard), background var(--dur-fast) var(--ease-standard);
}
.org-logo-drop:hover { border-color: var(--orange-500); background: var(--surface-sunken); }
.logo-file-input { display: none; }
.org-keyform {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3);
  background: var(--surface-sunken);
  border-radius: var(--radius-md);
}
.org-keyform-actions { display: flex; gap: var(--space-2); }
.org-main { display: flex; flex-direction: column; gap: var(--space-1); min-width: 0; }
.org-name { font-family: var(--font-display); font-weight: var(--fw-semibold); color: var(--text-strong); overflow-wrap: anywhere; }
.org-slug { font: var(--text-body-sm); color: var(--text-muted); overflow-wrap: anywhere; }
.org-meta { display: flex; align-items: center; gap: var(--space-3); flex-shrink: 0; }
.org-count { font: var(--text-body-sm); color: var(--text-muted); }

.load-more { display: flex; flex-direction: column; align-items: center; gap: var(--space-2); padding-top: var(--space-4); }
.load-more-count { font: var(--text-body-sm); color: var(--text-muted); }

@media (max-width: 900px) {
  /* minmax(0, 1fr) — not bare 1fr — so wide children can't blow out the track */
  .sa-grid { grid-template-columns: minmax(0, 1fr); }
}

@media (max-width: 640px) {
  .superadmin { padding: calc(var(--space-6) + env(safe-area-inset-top, 0px)) var(--space-4) var(--space-6); }
  .org-row { flex-wrap: wrap; }
  /* Let the name/meta stack and the badges wrap so a row can't force overflow */
  .org-top { flex-wrap: wrap; }
  .org-meta { width: 100%; justify-content: flex-start; flex-wrap: wrap; }
  /* Search + slug suffix go full-width / wrap so they can't push the layout wide */
  .org-search { max-width: none; width: 100%; }
  .slug-field { flex-wrap: wrap; }
}

.ingest-sub {
  font: var(--text-caption);
  color: var(--text-muted);
  margin: var(--space-2) 0 var(--space-3);
  line-height: 1.5;
}
.ingest-row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) 0;
  border-bottom: 1px solid var(--border-subtle);
}
.ingest-row:last-child { border-bottom: none; }
.ingest-main { flex: 1; min-width: 0; }
.ingest-id {
  display: block;
  font-family: var(--font-ui);
  font-weight: var(--fw-semibold);
  font-size: var(--fs-sm);
  overflow-wrap: anywhere;
}
.ingest-meta {
  display: block;
  font: var(--text-caption);
  color: var(--text-muted);
}
.ingest-err {
  display: block;
  font: var(--text-caption);
  color: var(--red-500);
  overflow-wrap: anywhere;
}
</style>
