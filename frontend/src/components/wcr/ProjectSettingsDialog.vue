<script setup lang="ts">
import { CalendarRange, CheckCircle2, Loader2, Plus, Upload, UserPlus, Users, X } from 'lucide-vue-next'
import { inject, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import AppButton from '../ui/AppButton.vue'
import AppInput from '../ui/AppInput.vue'
import AppSelect from '../ui/AppSelect.vue'
import Dialog from '../ui/Dialog.vue'
import { WCR_WIZARD } from './wcrReport'
import { fmtShort, wcrApi, type WcrClient, type WcrProjectAccess } from '../../lib/wcr'
import { useAuthStore } from '../../stores/auth'
import { useToastStore } from '../../stores/toasts'

const open = defineModel<boolean>('open', { default: false })

const wizard = inject(WCR_WIZARD)!
const { state } = wizard
const auth = useAuthStore()
const toasts = useToastStore()
const router = useRouter()

const saving = ref(false)
// Project name / number / initials are one value now — the single field below
// writes all three columns (legacy projects seed from `number`).
const form = reactive({
  number: '', lookahead_days: '7',
  clients: [{ name: '', email: '' }] as WcrClient[],
  distribution: [''] as string[],
  pe: { title: 'Project Executive', name: '', phone: '', email: '' },
  pm: { title: 'Project Manager', name: '', phone: '', email: '' },
  super: { title: 'Superintendent', name: '', phone: '', email: '' },
})

function addClient() {
  form.clients = [...form.clients, { name: '', email: '' }]
}

function removeClient(index: number) {
  form.clients = form.clients.filter((_, i) => i !== index)
}

function addDistribution() {
  form.distribution = [...form.distribution, '']
}

function removeDistribution(index: number) {
  form.distribution = form.distribution.filter((_, i) => i !== index)
}

// Access (admin-only): who can work this project besides its creator
const access = ref<WcrProjectAccess | null>(null)
const grantPick = ref('')
const accessBusy = ref(false)

function seed() {
  const p = state.project
  if (!p) return
  form.number = p.number
  form.clients = p.clients.length
    ? p.clients.map((c) => ({ name: c.name, email: c.email }))
    : [{ name: '', email: '' }]
  form.distribution = p.distribution.length ? [...p.distribution] : ['']
  form.lookahead_days = String(p.lookahead_days)
  for (const key of ['pe', 'pm', 'super'] as const) {
    const src = p.team[key] ?? { title: '', name: '', phone: '', email: '' }
    Object.assign(form[key], {
      title: src.title || form[key].title,
      name: src.name ?? '', phone: src.phone ?? '', email: src.email ?? '',
    })
  }
}

async function loadAccess() {
  if (!auth.isAdmin || !state.project) return
  const res = await wcrApi.getAccess(state.project.id)
  if (res.success && res.data) access.value = res.data
}

watch(open, (isOpen) => {
  if (isOpen) {
    seed()
    grantPick.value = ''
    confirmComplete.value = false
    void loadAccess()
  }
})

// Baseline schedule — the original/contract file; uploading re-freezes every
// schedule-backed milestone's "Orig. Sched" date (overwrites prior values).
const baselineInput = ref<HTMLInputElement | null>(null)
const baselineBusy = ref(false)

async function onBaselinePick(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  baselineBusy.value = true
  await wizard.uploadBaseline(file)
  baselineBusy.value = false
}

// Completing is reversible (Reactivate on the projects page), so a two-click
// inline confirm is enough — no nested dialog.
const confirmComplete = ref(false)
const completing = ref(false)

async function completeProject() {
  if (!state.project) return
  if (!confirmComplete.value) {
    confirmComplete.value = true
    return
  }
  completing.value = true
  const res = await wcrApi.archiveProject(state.project.id)
  completing.value = false
  if (res.success) {
    toasts.success(`${state.project.name} marked complete`)
    open.value = false
    void router.push({ name: 'wcr-projects' })
  } else {
    confirmComplete.value = false
    toasts.error(res.error ?? 'Could not complete the project')
  }
}

async function save() {
  const number = form.number.trim()
  if (!number) {
    toasts.error('Project number is required')
    return
  }
  saving.value = true
  const ok = await wizard.updateProject({
    name: number, number, initials: number,
    clients: form.clients
      .map((c) => ({ name: c.name.trim(), email: c.email.trim() }))
      .filter((c) => c.name || c.email),
    distribution: form.distribution.map((e) => e.trim()).filter(Boolean),
    pe: form.pe, pm: form.pm, super: form.super,
    lookahead_days: parseInt(form.lookahead_days, 10) || undefined,
  })
  saving.value = false
  if (ok) open.value = false
}

async function grant() {
  if (!grantPick.value || !state.project) return
  accessBusy.value = true
  const res = await wcrApi.grantAccess(state.project.id, grantPick.value)
  accessBusy.value = false
  if (res.success) {
    toasts.success('Access granted')
    grantPick.value = ''
    await loadAccess()
  } else {
    toasts.error(res.error ?? 'Could not grant access')
  }
}

async function revoke(userId: string, name: string) {
  if (!state.project) return
  const res = await wcrApi.revokeAccess(state.project.id, userId)
  if (res.success) {
    toasts.success(`Access removed for ${name}`)
    await loadAccess()
  } else {
    toasts.error(res.error ?? 'Could not remove access')
  }
}
</script>

<template>
  <Dialog
    v-model:open="open"
    title="Project settings"
    description="Every field is editable — changes are recorded in the project's audit log."
    :width="640"
  >
    <div class="form-grid">
      <AppInput v-model="form.number" label="Project number" required />
      <AppInput v-model="form.lookahead_days" label="Lookahead (days)" type="number" />
    </div>
    <div class="clients-block">
      <p class="label">Clients</p>
      <div v-for="(c, i) in form.clients" :key="i" class="client-row">
        <AppInput v-model="c.name" label="Name" />
        <AppInput v-model="c.email" label="Email" type="email" />
        <button
          v-if="form.clients.length > 1"
          type="button"
          class="client-remove"
          :aria-label="`Remove client ${i + 1}`"
          @click="removeClient(i)"
        >
          <X aria-hidden="true" />
        </button>
      </div>
      <AppButton variant="ghost" size="sm" @click="addClient">
        <Plus class="btn-ic" aria-hidden="true" /> Add client
      </AppButton>
      <p class="clients-hint">
        Names appear on the report header · emails go in the report email's To line.
      </p>
    </div>
    <div class="clients-block">
      <p class="label">Distribution list</p>
      <div v-for="(_, i) in form.distribution" :key="i" class="client-row client-row--single">
        <AppInput v-model="form.distribution[i]" label="Email" type="email" />
        <button
          v-if="form.distribution.length > 1"
          type="button"
          class="client-remove"
          :aria-label="`Remove distribution email ${i + 1}`"
          @click="removeDistribution(i)"
        >
          <X aria-hidden="true" />
        </button>
      </div>
      <AppButton variant="ghost" size="sm" @click="addDistribution">
        <Plus class="btn-ic" aria-hidden="true" /> Add email
      </AppButton>
      <p class="clients-hint">
        Also receive the weekly report email (To line) — never shown on the PDF.
      </p>
    </div>
    <div class="team-grid">
      <div v-for="(role, key) in { pe: 'Project Executive', pm: 'Project Manager', super: 'Superintendent' }" :key="key" class="team-col">
        <p class="label">{{ role }}</p>
        <AppInput v-model="form[key].name" label="Name" />
        <AppInput v-model="form[key].phone" label="Phone" />
        <AppInput v-model="form[key].email" label="Email" />
      </div>
    </div>

    <section class="baseline">
      <h3 class="baseline-title">
        <CalendarRange class="baseline-ic" aria-hidden="true" />
        Baseline schedule
      </h3>
      <p class="baseline-sub">
        The original (contract) schedule. Milestone “Orig. Sched” dates freeze
        from this file, so the report compares original vs. current dates —
        uploading a new baseline <b>overwrites</b> the original dates on every
        schedule-backed milestone. Weekly syncs never change it.
      </p>
      <div class="baseline-row">
        <p v-if="state.project?.baseline_sync" class="baseline-file">
          <span class="baseline-name" :title="state.project.baseline_sync.filename">
            {{ state.project.baseline_sync.filename }}
          </span>
          <span class="baseline-meta">
            {{ state.project.baseline_sync.n_tasks }} tasks ·
            {{ fmtShort(state.project.baseline_sync.synced_at.slice(0, 10)) }}
          </span>
        </p>
        <p v-else class="baseline-file baseline-file--none">
          No baseline yet — upload the contract schedule, or the first weekly
          sync will stand in for it.
        </p>
        <AppButton
          variant="secondary"
          size="sm"
          :disabled="baselineBusy"
          @click="baselineInput?.click()"
        >
          <Loader2 v-if="baselineBusy" class="btn-ic spin" aria-hidden="true" />
          <Upload v-else class="btn-ic" aria-hidden="true" />
          {{ state.project?.baseline_sync ? 'Replace baseline' : 'Upload baseline' }}
        </AppButton>
        <input
          ref="baselineInput"
          type="file"
          accept=".mpp,.xml,.mpx"
          class="visually-hidden"
          aria-label="Baseline schedule file"
          @change="onBaselinePick"
        />
      </div>
    </section>

    <section v-if="auth.isAdmin" class="access">
      <h3 class="access-title">
        <Users class="access-ic" aria-hidden="true" />
        Project access
      </h3>
      <p class="access-sub">
        Grant another project manager access — for example while
        {{ access?.creator?.name || 'the creator' }} is on leave. The creator
        always keeps access.
      </p>
      <ul v-if="access" class="access-list">
        <li v-if="access.creator" class="access-row">
          <span class="access-name">{{ access.creator.name }}</span>
          <span class="access-email">{{ access.creator.email }}</span>
          <span class="access-role label">Creator</span>
        </li>
        <li v-for="g in access.granted" :key="g.user_id" class="access-row">
          <span class="access-name">{{ g.name }}</span>
          <span class="access-email">{{ g.email }}</span>
          <span class="access-role label">Granted {{ fmtShort(g.granted_at.slice(0, 10)) }}</span>
          <AppButton variant="ghost" size="sm" @click="revoke(g.user_id, g.name)">Remove</AppButton>
        </li>
      </ul>
      <div v-if="access && access.candidates.length" class="access-grant">
        <AppSelect
          v-model="grantPick"
          :options="[
            { value: '', label: 'Add a project manager…' },
            ...access.candidates.map((c) => ({ value: c.id, label: `${c.name} — ${c.email}` })),
          ]"
          aria-label="Project manager to grant access"
        />
        <AppButton variant="secondary" size="sm" :disabled="!grantPick || accessBusy" @click="grant">
          <UserPlus class="btn-ic" aria-hidden="true" /> Grant access
        </AppButton>
      </div>
      <p v-else-if="access" class="access-sub access-sub--faint">
        No other project managers to grant. Invite them from Team first.
      </p>
    </section>

    <section class="complete">
      <h3 class="complete-title">
        <CheckCircle2 class="complete-ic" aria-hidden="true" />
        Project complete?
      </h3>
      <p class="complete-sub">
        Marking it complete ends weekly reporting and moves it to the Completed
        section on the projects page. Past reports stay in the report archive,
        and you can reactivate it anytime.
      </p>
      <AppButton
        :variant="confirmComplete ? 'primary' : 'secondary'"
        size="sm"
        :loading="completing"
        class="complete-btn"
        @click="completeProject"
      >
        {{ confirmComplete ? 'Confirm — mark complete' : 'Mark project complete' }}
      </AppButton>
    </section>

    <template #footer>
      <AppButton variant="ghost" @click="open = false">Cancel</AppButton>
      <AppButton :loading="saving" @click="save">Save changes</AppButton>
    </template>
  </Dialog>
</template>

<style scoped>
.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3) var(--space-4);
}
.clients-block {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-2);
  margin-top: var(--space-4);
}
.client-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto;
  gap: var(--space-3);
  align-items: end;
  width: 100%;
}
.client-row--single {
  grid-template-columns: minmax(0, 1fr) auto;
}
.client-remove {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  margin-bottom: 2px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: none;
  color: var(--text-muted);
  cursor: pointer;
}
.client-remove:hover {
  color: var(--color-danger, #b3261e);
  border-color: currentColor;
}
.client-remove svg {
  width: 16px;
  height: 16px;
}
.clients-hint {
  font: var(--text-caption);
  color: var(--text-faint);
}
.team-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-4);
  margin-top: var(--space-4);
}
.team-col {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.access {
  margin-top: var(--space-5);
  border-top: 1px solid var(--border-subtle);
  padding-top: var(--space-4);
}
.access-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-family: var(--font-ui);
  font-size: var(--fs-base);
  font-weight: var(--fw-bold);
  letter-spacing: var(--ls-snug);
}
.access-ic {
  width: 16px;
  height: 16px;
  color: var(--navy-700);
}
.access-sub {
  font: var(--text-caption);
  color: var(--text-muted);
  margin-top: var(--space-1);
  line-height: 1.55;
}
.access-sub--faint {
  color: var(--text-faint);
  margin-top: var(--space-2);
}
.access-list {
  list-style: none;
  margin-top: var(--space-3);
}
.access-row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) 0;
  border-bottom: 1px solid var(--border-subtle);
  font: var(--text-caption);
  flex-wrap: wrap;
}
.access-row:last-child {
  border-bottom: none;
}
.access-name {
  font-weight: var(--fw-semibold);
}
.access-email {
  color: var(--text-muted);
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
.access-grant {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  margin-top: var(--space-3);
  flex-wrap: wrap;
}
.baseline {
  margin-top: var(--space-5);
  border-top: 1px solid var(--border-subtle);
  padding-top: var(--space-4);
}
.baseline-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-family: var(--font-ui);
  font-size: var(--fs-base);
  font-weight: var(--fw-bold);
  letter-spacing: var(--ls-snug);
}
.baseline-ic {
  width: 16px;
  height: 16px;
  color: var(--navy-700);
}
.baseline-sub {
  font: var(--text-caption);
  color: var(--text-muted);
  margin-top: var(--space-1);
  line-height: 1.55;
}
.baseline-row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin-top: var(--space-3);
  flex-wrap: wrap;
}
.baseline-file {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1;
}
.baseline-file--none {
  font: var(--text-caption);
  color: var(--text-faint);
}
.baseline-name {
  font-family: var(--font-ui);
  font-weight: var(--fw-semibold);
  font-size: var(--fs-sm);
  max-width: 320px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.baseline-meta {
  font: var(--text-caption);
  color: var(--text-muted);
}
.spin {
  animation: spin 1s linear infinite;
}
@keyframes spin {
  to { transform: rotate(360deg); }
}
.complete {
  margin-top: var(--space-5);
  border-top: 1px solid var(--border-subtle);
  padding-top: var(--space-4);
}
.complete-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-family: var(--font-ui);
  font-size: var(--fs-base);
  font-weight: var(--fw-bold);
  letter-spacing: var(--ls-snug);
}
.complete-ic {
  width: 16px;
  height: 16px;
  color: var(--green-500);
}
.complete-sub {
  font: var(--text-caption);
  color: var(--text-muted);
  margin-top: var(--space-1);
  line-height: 1.55;
}
.complete-btn {
  margin-top: var(--space-3);
}
.btn-ic {
  width: 14px;
  height: 14px;
}
@media (max-width: 640px) {
  .form-grid,
  .team-grid {
    grid-template-columns: 1fr;
  }
  .client-row {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
