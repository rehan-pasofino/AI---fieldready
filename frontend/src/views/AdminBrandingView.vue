<script setup lang="ts">
import { AppWindow, ArrowLeft, Building2 } from 'lucide-vue-next'
import { computed, onMounted, reactive, ref } from 'vue'

import AppLayout from '../components/layout/AppLayout.vue'
import AppBanner from '../components/ui/AppBanner.vue'
import AppButton from '../components/ui/AppButton.vue'
import AppCard from '../components/ui/AppCard.vue'
import AppInput from '../components/ui/AppInput.vue'
import WhiteLabelPreview from '../components/ui/WhiteLabelPreview.vue'
import { apiDelete, apiGet, apiPut, apiUpload } from '../lib/api'
import { useToastStore } from '../stores/toasts'

const toasts = useToastStore()

interface Branding {
  company_name: string | null
  contact_email: string | null
  phone: string | null
  address: string | null
  website: string | null
  logo_url: string | null
  logo: string | null // effective logo (uploaded file > logo_url)
  has_logo_file: boolean
}

// Plain string fields for the form controls; nulls from the API map to ''.
const form = reactive({
  company_name: '',
  contact_email: '',
  phone: '',
  address: '',
  website: '',
  logo_url: '',
})
const loading = ref(true)
const saving = ref(false)
const error = ref<string | null>(null)

// Uploaded-logo state (separate from the text/URL form)
const hasLogoFile = ref(false)
const effectiveLogo = ref<string | null>(null)
const uploadingLogo = ref(false)
const dragging = ref(false)
const fileInput = ref<HTMLInputElement | null>(null)
const LOGO_ACCEPT = '.png,.jpg,.jpeg,.webp,.svg,image/*'

const hasPreview = computed(
  () => !!(form.company_name || effectiveLogo.value || form.contact_email),
)

function applyBranding(data: Branding) {
  Object.assign(form, {
    company_name: data.company_name ?? '',
    contact_email: data.contact_email ?? '',
    phone: data.phone ?? '',
    address: data.address ?? '',
    website: data.website ?? '',
    logo_url: data.logo_url ?? '',
  })
  hasLogoFile.value = data.has_logo_file
  effectiveLogo.value = data.logo
}

async function load() {
  const res = await apiGet<Branding>('/api/admin/branding')
  if (res.data) applyBranding(res.data)
  loading.value = false
}

async function save() {
  saving.value = true
  error.value = null
  const res = await apiPut<Branding>('/api/admin/branding', { ...form })
  saving.value = false
  if (!res.success || !res.data) {
    toasts.error(res.error ?? 'Could not save branding.')
    return
  }
  applyBranding(res.data)
  toasts.success('Branding saved')
}

async function uploadLogo(file: File) {
  uploadingLogo.value = true
  const fd = new FormData()
  fd.append('file', file)
  const res = await apiUpload<Branding>('/api/admin/branding/logo', fd)
  uploadingLogo.value = false
  if (!res.success || !res.data) {
    toasts.error(res.error ?? 'Could not upload the logo.')
    return
  }
  applyBranding(res.data)
  toasts.success('Logo uploaded')
}
function onLogoPicked(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (file) uploadLogo(file)
  input.value = ''
}
function onLogoDrop(e: DragEvent) {
  dragging.value = false
  const file = e.dataTransfer?.files?.[0]
  if (file) uploadLogo(file)
}
async function removeLogo() {
  const res = await apiDelete<Branding>('/api/admin/branding/logo')
  if (!res.success || !res.data) {
    toasts.error(res.error ?? 'Could not remove the logo.')
    return
  }
  applyBranding(res.data)
  toasts.info('Uploaded logo removed')
}

onMounted(load)
</script>

<template>
  <AppLayout>
    <div class="branding">
      <RouterLink to="/settings" class="back-link">
        <ArrowLeft aria-hidden="true" /> Settings
      </RouterLink>
      <header class="branding-head">
        <p class="page-eyebrow label">Branding</p>
        <p class="page-sub">
          Your logo appears across the app for your team (and on their login page), and these
          details letterhead your company documents.
        </p>
      </header>

      <AppBanner v-if="error" tone="error">{{ error }}</AppBanner>

      <div class="branding-grid">
        <AppCard>
          <h2 class="card-title">
            <Building2 class="title-ic" aria-hidden="true" />
            Company details
          </h2>
          <form class="branding-form" @submit.prevent="save">
            <AppInput v-model="form.company_name" label="Company name" placeholder="Acme Construction" />

            <div class="logo-field">
              <p class="field-lite-label">Company logo</p>
              <div v-if="hasLogoFile && effectiveLogo" class="logo-current">
                <img :src="effectiveLogo" alt="Current logo" class="logo-current-img" />
                <AppButton variant="ghost" size="sm" type="button" @click="removeLogo">
                  Remove
                </AppButton>
              </div>
              <div
                class="logo-drop"
                :class="{ 'logo-drop--drag': dragging }"
                role="button"
                tabindex="0"
                @click="fileInput?.click()"
                @keydown.enter.prevent="fileInput?.click()"
                @dragover.prevent="dragging = true"
                @dragleave.prevent="dragging = false"
                @drop.prevent="onLogoDrop"
              >
                <input
                  ref="fileInput"
                  type="file"
                  :accept="LOGO_ACCEPT"
                  class="logo-input"
                  @change="onLogoPicked"
                />
                <span v-if="uploadingLogo">Uploading…</span>
                <span v-else>
                  {{ hasLogoFile ? 'Replace logo' : 'Drop an image or browse' }} · PNG/JPG/WEBP/SVG · ≤2 MB
                </span>
              </div>
              <AppInput
                v-model="form.logo_url"
                label="…or a logo URL"
                type="url"
                placeholder="https://…/logo.png"
                hint="Used when no logo is uploaded — an uploaded logo takes precedence."
              />
            </div>
            <AppInput v-model="form.contact_email" label="Contact email" type="email" placeholder="user@example.com" />
            <AppInput v-model="form.phone" label="Phone" placeholder="(555) 123-4567" />
            <AppInput v-model="form.website" label="Website" type="url" placeholder="https://company.com" />
            <AppInput v-model="form.address" label="Address" placeholder="123 Main St, City, ST" />

            <div class="save-row">
              <AppButton type="submit" :loading="saving" :disabled="saving || loading">
                Save branding
              </AppButton>
            </div>
          </form>
        </AppCard>

        <AppCard variant="inverse" class="preview-card">
          <p class="label preview-eyebrow">Letterhead preview</p>
          <div v-if="hasPreview" class="letterhead">
            <img v-if="effectiveLogo" :src="effectiveLogo" alt="" class="letterhead-logo" />
            <p class="letterhead-name">{{ form.company_name || 'Your Company' }}</p>
            <div class="letterhead-contact">
              <span v-if="form.contact_email">{{ form.contact_email }}</span>
              <span v-if="form.phone">{{ form.phone }}</span>
              <span v-if="form.website">{{ form.website }}</span>
              <span v-if="form.address">{{ form.address }}</span>
            </div>
          </div>
          <p v-else class="preview-empty">Fill in your details to preview the letterhead.</p>
        </AppCard>
      </div>

      <AppCard>
        <h2 class="card-title">
          <AppWindow class="title-ic" aria-hidden="true" />
          App preview
        </h2>
        <p class="muted">How your logo appears in the app and on your login page.</p>
        <WhiteLabelPreview
          :logo="form.logo_url || effectiveLogo"
          :org-name="form.company_name || 'Your Company'"
        />
      </AppCard>
    </div>
  </AppLayout>
</template>

<style scoped>
.branding {
  display: flex;
  flex-direction: column;
  gap: var(--space-6);
  max-width: var(--content-max-width);
}
/* Back to Settings — the mobile entry point (desktop uses the sidebar) */
.back-link {
  display: none;
  align-items: center;
  gap: var(--space-2);
  font-family: var(--font-ui);
  font-size: var(--fs-sm);
  font-weight: var(--fw-semibold);
  color: var(--text-muted);
}
.back-link svg { width: 16px; height: 16px; }
@media (max-width: 1023px) {
  .back-link { display: inline-flex; }
}

.branding-head { display: flex; flex-direction: column; }
.page-eyebrow { margin-bottom: var(--space-2); }
.page-sub {
  font: var(--text-body);
  color: var(--text-muted);
  max-width: 60ch;
}
.muted { color: var(--text-muted); font: var(--text-body-sm); }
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

.branding-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) minmax(0, 0.8fr);
  gap: var(--space-6);
  align-items: start;
}
.branding :deep(.card) { display: flex; flex-direction: column; gap: var(--space-4); }

.branding-form { display: flex; flex-direction: column; gap: var(--space-4); }
.save-row { display: flex; align-items: center; gap: var(--space-3); margin-top: var(--space-1); }

.logo-field { display: flex; flex-direction: column; gap: var(--space-2); }
.field-lite-label { font: var(--text-label); color: var(--text-strong); }
.logo-current {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3);
  background: var(--surface-sunken);
  border-radius: var(--radius-md);
}
.logo-current-img { height: 40px; max-width: 160px; object-fit: contain; }
.logo-drop {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 68px;
  padding: var(--space-3);
  border: 1.5px dashed var(--border-default);
  border-radius: var(--radius-md);
  color: var(--text-muted);
  font: var(--text-body-sm);
  text-align: center;
  cursor: pointer;
  transition: border-color var(--dur-fast) var(--ease-standard), background var(--dur-fast) var(--ease-standard);
}
.logo-drop:hover,
.logo-drop--drag { border-color: var(--orange-500); background: var(--surface-sunken); }
.logo-input { display: none; }

.preview-card { position: sticky; top: var(--space-6); }
.preview-eyebrow { color: var(--text-on-navy-muted); }

.letterhead {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-5);
  background: var(--white);
  border-radius: var(--radius-md);
}
.letterhead-logo { max-height: 48px; max-width: 180px; object-fit: contain; }
.letterhead-name {
  font-family: var(--font-display);
  font-weight: var(--fw-bold);
  font-size: var(--fs-lg);
  color: var(--text-strong);
}
.letterhead-contact {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font: var(--text-body-sm);
  color: var(--text-muted);
}
.preview-empty { color: var(--text-on-navy-muted); font: var(--text-body-sm); }

@media (max-width: 900px) {
  .branding-grid { grid-template-columns: 1fr; }
  .preview-card { position: static; }
}
</style>
