<script setup lang="ts">
import { ArchiveRestore, CalendarClock, CheckCircle2, FolderPlus, Milestone, Plus, Search, X } from 'lucide-vue-next'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import AppLayout from '../components/layout/AppLayout.vue'
import WcrArchive from '../components/wcr/WcrArchive.vue'
import AppButton from '../components/ui/AppButton.vue'
import AppInput from '../components/ui/AppInput.vue'
import Badge from '../components/ui/Badge.vue'
import Dialog from '../components/ui/Dialog.vue'
import EmptyState from '../components/ui/EmptyState.vue'
import MetricCard from '../components/ui/MetricCard.vue'
import Skeleton from '../components/ui/Skeleton.vue'
import { useToastStore } from '../stores/toasts'
import { fmtShort, wcrApi, type WcrProjectSummary, type WcrStats } from '../lib/wcr'

const route = useRoute()
const router = useRouter()
const toasts = useToastStore()

const loading = ref(true)
const error = ref('')
const projects = ref<WcrProjectSummary[]>([])
const completed = ref<WcrProjectSummary[]>([])
const stats = ref<WcrStats | null>(null)

// Client-side project filter (the full list is already loaded) with ?q= URL
// state, mirroring the dashboard's meeting search.
const search = ref(typeof route.query.q === 'string' ? route.query.q : '')
watch(search, (q) => {
  const query = { ...route.query }
  if (q.trim()) query.q = q.trim()
  else delete query.q
  router.replace({ query })
})
const filtered = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return projects.value
  return projects.value.filter((p) =>
    [p.name, p.number, p.pm_name].some((s) => s?.toLowerCase().includes(q)),
  )
})

const createOpen = ref(false)
const creating = ref(false)
// Project name / number / initials are the same value now — one field feeds
// all three (the Classic PDF keeps its three labeled boxes, same value each).
const form = reactive({
  number: '',
  clients: [{ name: '', email: '' }],
  distribution: [''],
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

const heroCaption = computed(() => {
  const s = stats.value
  if (!s) return ''
  const week = `week ending ${fmtShort(s.week_ending)}`
  if (s.due_this_week === 0 && s.generated_this_week > 0) {
    return `All ${s.generated_this_week} generated — ${week}`
  }
  return `of ${s.active_projects} active project${s.active_projects === 1 ? '' : 's'} · ${week}`
})

function pct(p: WcrProjectSummary): number {
  return p.n_tasks ? Math.round((100 * p.n_done) / p.n_tasks) : 0
}

function state(p: WcrProjectSummary): 'generated' | 'due' | 'setup' {
  if (p.last_generated) return 'generated'
  return p.has_sync ? 'due' : 'setup'
}

async function load() {
  loading.value = true
  const [projRes, doneRes, statsRes] = await Promise.all([
    wcrApi.listProjects(),
    wcrApi.listProjects(true),
    wcrApi.getStats(),
  ])
  if (projRes.success && projRes.data) projects.value = projRes.data
  else error.value = projRes.error ?? 'Could not load projects'
  // The completed list is secondary — a failure never blocks the page
  if (doneRes.success && doneRes.data) completed.value = doneRes.data
  if (statsRes.success && statsRes.data) stats.value = statsRes.data
  else if (!error.value) error.value = statsRes.error ?? 'Could not load report stats'
  loading.value = false
}

const reactivating = ref('')
async function reactivate(p: WcrProjectSummary) {
  reactivating.value = p.id
  const res = await wcrApi.reactivateProject(p.id)
  reactivating.value = ''
  if (res.success) {
    toasts.success(`${p.name} is active again`)
    await load()
  } else {
    toasts.error(res.error ?? 'Could not reactivate the project')
  }
}

async function create() {
  const number = form.number.trim()
  if (!number) {
    toasts.error('Project number is required')
    return
  }
  creating.value = true
  const res = await wcrApi.createProject({
    name: number, number, initials: number,
    clients: form.clients
      .map((c) => ({ name: c.name.trim(), email: c.email.trim() }))
      .filter((c) => c.name || c.email),
    distribution: form.distribution.map((e) => e.trim()).filter(Boolean),
    pe: form.pe, pm: form.pm, super: form.super,
  })
  creating.value = false
  if (res.success && res.data) {
    createOpen.value = false
    toasts.success('Project created — now sync its schedule')
    router.push({ name: 'wcr-report', params: { projectId: res.data.id } })
  } else {
    toasts.error(res.error ?? 'Could not create the project')
  }
}

onMounted(load)
</script>

<template>
  <AppLayout>
  <div class="wcr-projects">
    <!-- Exec band: the honest Friday number + this week's outcome -->
    <div v-if="loading" class="bento">
      <Skeleton height="132px" radius="var(--radius-xl)" />
      <Skeleton height="132px" radius="var(--radius-lg)" />
    </div>
    <div v-else-if="stats && stats.active_projects > 0" class="bento">
      <div class="hero rise" style="--i: 0">
        <img src="/brand/graphics/bg-motif.svg" alt="" class="hero-motif" aria-hidden="true" />
        <p class="label hero-label">Reports due this week</p>
        <p class="hero-value">{{ stats.due_this_week }}</p>
        <p class="hero-caption">{{ heroCaption }}</p>
      </div>
      <!-- Delay days deliberately NOT aggregated here — an org-wide number
           reads as if it belongs to one project. Each card carries its own. -->
      <div class="bento-side">
        <MetricCard
          class="rise" style="--i: 1"
          label="Generated this week"
          :value="stats.generated_this_week"
          tone="done"
        />
      </div>
    </div>

    <header class="page-head">
      <div>
        <p class="page-eyebrow label">Weekly client reports</p>
        <p class="page-sub">
          Every weekly PDF is a rendering of data — schedules sync, milestones point,
          tallies compute. Set a project up once; Fridays take ten minutes.
        </p>
      </div>
      <div class="page-actions">
        <AppButton @click="createOpen = true"><Plus class="btn-ic" />New project</AppButton>
      </div>
    </header>

    <div v-if="error" class="banner-error" role="alert">{{ error }}</div>

    <form v-if="!loading && projects.length" class="proj-search" @submit.prevent>
      <Search class="search-icon" aria-hidden="true" />
      <input
        v-model="search"
        type="search"
        placeholder="Search projects…"
        aria-label="Search projects"
      />
      <button v-if="search" type="button" class="search-clear" @click="search = ''">
        Clear
      </button>
    </form>

    <div v-if="loading" class="grid">
      <Skeleton v-for="i in 2" :key="i" height="150px" />
    </div>

    <EmptyState
      v-else-if="projects.length === 0"
      title="No projects yet"
      compact
    >
      <template #icon><FolderPlus /></template>
      Create the first project to start producing weekly client reports.
    </EmptyState>

    <p v-else-if="filtered.length === 0" class="search-empty">
      No projects match “{{ search.trim() }}”.
    </p>

    <div v-else class="grid">
      <article
        v-for="p in filtered"
        :key="p.id"
        class="proj-card"
        :class="`proj-card--${state(p)}`"
        role="link"
        tabindex="0"
        @click="router.push({ name: 'wcr-report', params: { projectId: p.id } })"
        @keydown.enter="router.push({ name: 'wcr-report', params: { projectId: p.id } })"
      >
        <div class="proj-top">
          <div class="proj-id">
            <!-- number === name on merged-field projects; don't print it twice -->
            <p v-if="p.number !== p.name" class="proj-number label">{{ p.number }}</p>
            <h2 class="proj-name">{{ p.name }}</h2>
            <p class="proj-pm">{{ p.pm_name || '—' }}</p>
          </div>
          <Badge v-if="state(p) === 'generated'" tone="success">
            Generated {{ fmtShort(p.last_generated) }}
          </Badge>
          <Badge v-else-if="state(p) === 'due'" tone="accent" solid>Report due</Badge>
          <Badge v-else tone="warning">Needs setup</Badge>
        </div>

        <template v-if="p.has_sync">
          <div class="proj-progress" :aria-label="`${pct(p)}% of tasks complete`">
            <div class="proj-progress-track">
              <div class="proj-progress-fill" :style="{ width: pct(p) + '%' }" />
            </div>
            <span class="proj-progress-num">{{ pct(p) }}%</span>
          </div>
          <p class="proj-meta">
            <span class="proj-meta-item">
              {{ p.n_done }} of {{ p.n_tasks }} tasks complete
            </span>
            <span v-if="p.next_milestone" class="proj-meta-item">
              <Milestone class="meta-ic" aria-hidden="true" />
              {{ p.next_milestone.label }} · {{ fmtShort(p.next_milestone.date) }}
            </span>
            <span
              v-if="p.delay_days > 0"
              class="proj-meta-item proj-meta-item--delay"
            >
              <CalendarClock class="meta-ic" aria-hidden="true" />
              {{ p.delay_days }} delay day{{ p.delay_days === 1 ? '' : 's' }}
            </span>
          </p>
        </template>
        <p v-else class="proj-meta">
          <span class="proj-meta-item">
            <CalendarClock class="meta-ic" aria-hidden="true" />
            No schedule synced yet — open to finish setup
          </span>
        </p>
      </article>
    </div>

    <!-- Completed projects — out of the weekly flow, but their record stays.
         Reports remain downloadable in the archive below. -->
    <section v-if="completed.length" class="done-section" aria-labelledby="done-title">
      <h2 id="done-title" class="done-title">
        <CheckCircle2 class="done-ic" aria-hidden="true" />
        Completed projects
        <span class="done-count">{{ completed.length }}</span>
      </h2>
      <div class="grid">
        <article v-for="p in completed" :key="p.id" class="proj-card proj-card--done">
          <div class="proj-top">
            <div class="proj-id">
              <p v-if="p.number !== p.name" class="proj-number label">{{ p.number }}</p>
              <h3 class="proj-name">{{ p.name }}</h3>
              <p class="proj-pm">{{ p.pm_name || '—' }}</p>
            </div>
            <Badge tone="neutral">Completed</Badge>
          </div>
          <p class="proj-meta">
            <span v-if="p.last_generated" class="proj-meta-item">
              Last report {{ fmtShort(p.last_generated) }}
            </span>
            <span v-if="p.n_tasks" class="proj-meta-item">
              {{ p.n_done }} of {{ p.n_tasks }} tasks complete
            </span>
          </p>
          <div class="done-actions">
            <AppButton
              variant="ghost"
              size="sm"
              :loading="reactivating === p.id"
              @click="reactivate(p)"
            >
              <ArchiveRestore class="btn-ic" aria-hidden="true" /> Reactivate
            </AppButton>
          </div>
        </article>
      </div>
      <p class="done-hint">
        Completed projects stop weekly reporting; their past reports stay in the
        report archive below.
      </p>
    </section>

    <WcrArchive />

    <Dialog v-model:open="createOpen" title="New project" description="Everything typed here is typed exactly once — every weekly report derives from it." :width="640">
      <div class="form-grid">
        <AppInput
          v-model="form.number"
          label="Project number"
          placeholder="DE-25-112 Smile Point Rosharon"
          required
        />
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
      <template #footer>
        <AppButton variant="ghost" @click="createOpen = false">Cancel</AppButton>
        <AppButton :loading="creating" @click="create">Create project</AppButton>
      </template>
    </Dialog>
  </div>
  </AppLayout>
</template>

<style scoped>
.wcr-projects {
  max-width: var(--content-max-width, 960px);
}
.page-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: var(--space-5);
  margin-bottom: var(--space-5);
}
.page-eyebrow {
  margin-bottom: var(--space-2);
}
.page-sub {
  font: var(--text-body);
  color: var(--text-muted);
  max-width: 52ch;
}
.page-actions {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  flex: none;
}

/* Exec band — the dashboard bento idiom (hero + metric tiles) */
.bento {
  display: grid;
  grid-template-columns: 1.4fr 1fr;
  gap: var(--space-4);
  margin-bottom: var(--space-6);
}
.bento-side {
  display: grid;
  gap: var(--space-3);
}
.bento-side :deep(.metric-card),
.bento-side > * {
  height: 100%;
}
.hero {
  position: relative;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: var(--space-1);
  padding: var(--space-8);
  border-radius: var(--radius-xl);
  background: var(--navy-900);
  color: var(--text-on-navy);
  box-shadow: var(--shadow-md);
}
.hero-motif {
  position: absolute;
  right: -10%;
  bottom: -30%;
  width: 60%;
  opacity: 0.08;
  pointer-events: none;
}
.hero-label { color: var(--text-on-navy-muted); }
.hero-value {
  font-family: var(--font-display);
  font-size: var(--fs-5xl);
  font-weight: var(--fw-bold);
  line-height: 1;
  color: var(--white);
  font-variant-numeric: tabular-nums;
}
.hero-caption { color: var(--text-on-navy-muted); font: var(--text-body-sm); }

/* Entrance stagger — neutralized under reduced-motion (base.css) */
.rise {
  animation: rise var(--dur-normal) var(--ease-out) backwards;
  animation-delay: calc(var(--i, 0) * 45ms);
}
@keyframes rise {
  from { opacity: 0; transform: translateY(10px); }
  to { opacity: 1; transform: translateY(0); }
}
.proj-search {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  max-width: 420px;
  padding: var(--space-2) var(--space-4);
  margin-bottom: var(--space-4);
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  transition: border-color var(--dur-fast) var(--ease-standard);
}
.proj-search:focus-within {
  border-color: var(--orange-500);
}
.search-icon {
  width: 18px;
  height: 18px;
  color: var(--text-muted);
  flex-shrink: 0;
}
.proj-search input {
  flex: 1;
  min-width: 0;
  border: none;
  background: transparent;
  font: var(--fw-regular) var(--fs-sm) var(--font-body);
  color: var(--text-strong);
  outline: none;
}
.proj-search input::placeholder {
  color: var(--text-muted);
}
.search-clear {
  border: none;
  background: none;
  font-family: var(--font-ui);
  font-size: var(--fs-2xs);
  font-weight: var(--fw-semibold);
  color: var(--text-muted);
  cursor: pointer;
}
.search-clear:hover { color: var(--text-strong); }
.search-empty {
  font: var(--text-body);
  color: var(--text-muted);
  padding: var(--space-4) 0;
}

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: var(--space-4);
}

.proj-card {
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-left: 4px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  padding: var(--space-5);
  box-shadow: var(--shadow-sm);
  cursor: pointer;
  transition: box-shadow var(--dur-fast) var(--ease-standard),
    transform var(--dur-fast) var(--ease-standard);
}
.proj-card:hover {
  box-shadow: var(--shadow-md);
  transform: translateY(-2px);
}
.proj-card:focus-visible {
  outline: none;
  box-shadow: 0 0 0 3px var(--ring-color, rgba(231, 71, 21, 0.28));
}
.proj-card--due {
  border-left-color: var(--orange-500);
}
.proj-card--generated {
  border-left-color: var(--green-500);
}
.proj-card--setup {
  border-left-color: var(--amber-500);
}

.proj-top {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: var(--space-3);
}
.proj-id {
  min-width: 0;
}
.proj-number {
  margin-bottom: 2px;
}
.proj-name {
  font-family: var(--font-ui);
  font-size: var(--fs-lg);
  font-weight: var(--fw-bold);
  letter-spacing: var(--ls-snug);
  line-height: var(--lh-snug);
}
.proj-pm {
  font: var(--text-caption);
  color: var(--text-muted);
  margin-top: 2px;
}

.proj-progress {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin-top: var(--space-4);
}
.proj-progress-track {
  flex: 1;
  height: 6px;
  background: var(--neutral-100);
  border-radius: 99px;
  overflow: hidden;
}
.proj-progress-fill {
  height: 100%;
  background: var(--navy-700);
  border-radius: 99px;
}
.proj-card--generated .proj-progress-fill {
  background: var(--green-500);
}
.proj-progress-num {
  font-family: var(--font-ui);
  font-size: var(--fs-2xs);
  font-weight: var(--fw-semibold);
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
}

.proj-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
  font: var(--text-caption);
  color: var(--text-muted);
  margin-top: var(--space-3);
}
.proj-meta-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.proj-meta-item--delay {
  color: var(--orange-500);
  font-weight: var(--fw-semibold);
}
.meta-ic {
  width: 14px;
  height: 14px;
}
.btn-ic {
  width: 16px;
  height: 16px;
}

/* Completed projects — quieter cards, no click-through (reporting is over) */
.done-section {
  margin-top: var(--space-8);
}
.done-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-family: var(--font-ui);
  font-size: var(--fs-base);
  font-weight: var(--fw-bold);
  letter-spacing: var(--ls-snug);
  margin-bottom: var(--space-4);
}
.done-ic {
  width: 18px;
  height: 18px;
  color: var(--green-500);
}
.done-count {
  font: var(--text-caption);
  font-weight: var(--fw-semibold);
  color: var(--text-muted);
  background: var(--neutral-100);
  border-radius: 99px;
  padding: 1px 8px;
}
.proj-card--done {
  cursor: default;
  border-left-color: var(--border-subtle);
}
.proj-card--done:hover {
  box-shadow: var(--shadow-sm);
  transform: none;
}
.proj-card--done .proj-name {
  color: var(--text-muted);
}
.done-actions {
  margin-top: var(--space-3);
}
.done-hint {
  font: var(--text-caption);
  color: var(--text-faint);
  margin-top: var(--space-3);
}
/* minmax(0, 1fr) — not bare 1fr — so the inputs' intrinsic min-width can't
   push columns past the dialog's padding */
.form-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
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
@media (max-width: 760px) {
  .bento {
    grid-template-columns: 1fr;
  }
  .page-head {
    flex-direction: column;
    gap: var(--space-3);
  }
  .form-grid,
  .team-grid {
    grid-template-columns: 1fr;
  }
  .client-row {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
