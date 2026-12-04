<script setup lang="ts">
import { ArrowLeft, Pencil, Plus, Settings2 } from 'lucide-vue-next'
import { computed, onMounted, onUnmounted, provide, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import AppButton from '../components/ui/AppButton.vue'
import AppLayout from '../components/layout/AppLayout.vue'
import Dialog from '../components/ui/Dialog.vue'
import ProjectSettingsDialog from '../components/wcr/ProjectSettingsDialog.vue'
import StepGate from '../components/wcr/StepGate.vue'
import StepGenerate from '../components/wcr/StepGenerate.vue'
import StepNotes from '../components/wcr/StepNotes.vue'
import StepReview from '../components/wcr/StepReview.vue'
import StepUpload from '../components/wcr/StepUpload.vue'
import WcrHistory from '../components/wcr/WcrHistory.vue'
import { createWcrWizard, WCR_WIZARD } from '../components/wcr/wcrReport'
import { useUiStore } from '../stores/ui'
import { fmtLong } from '../lib/wcr'

const route = useRoute()
const router = useRouter()
const ui = useUiStore()
const wizard = createWcrWizard()
provide(WCR_WIZARD, wizard)

const { state } = wizard

const settingsOpen = ref(false)

const STEPS = [
  'Sync schedule',
  'Review computed',
  'Field notes & photos',
  'Inspection gate',
  'Generate & send',
]

// The report's real start (custom PM-set date); end − 6 only as the
// pre-report-load fallback
const weekStart = computed(() => {
  if (state.report?.week_start) return fmtLong(state.report.week_start)
  const iso = wizard.weekEnding()
  if (!iso) return ''
  const d = new Date(iso + 'T00:00:00')
  d.setDate(d.getDate() - 6)
  return `${d.getMonth() + 1}/${d.getDate()}/${d.getFullYear()}`
})

// ---- Report dates dialog: 'edit' re-dates the open draft; 'next' starts the
// following report once the current one is generated (its dates are locked)
const datesOpen = ref(false)
const datesSaving = ref(false)
const datesMode = ref<'edit' | 'next'>('edit')
const dateForm = ref({ start: '', end: '' })
const dateError = computed(() => {
  const { start, end } = dateForm.value
  if (!start || !end) return 'Both dates are required'
  if (start > end) return 'The start date must be on or before the end date'
  if (
    datesMode.value === 'next' &&
    state.report &&
    end <= state.report.week_ending
  ) {
    return `The next report must end after the generated one (${fmtLong(state.report.week_ending)})`
  }
  return ''
})

function isoShift(iso: string, days: number): string {
  const d = new Date(iso + 'T00:00:00')
  d.setDate(d.getDate() + days)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function openDates() {
  if (!state.report) return
  datesMode.value = 'edit'
  dateForm.value = {
    start: state.report.week_start,
    end: state.report.week_ending,
  }
  datesOpen.value = true
}

function openNextReport() {
  if (!state.report || !state.project) return
  datesMode.value = 'next'
  // Default: pick up the day after the generated report; end on the usual
  // Friday when it's still ahead, else a week after the generated end
  const genEnd = state.report.week_ending
  const friday = state.project.week_ending
  dateForm.value = {
    start: isoShift(genEnd, 1),
    end: friday > genEnd ? friday : isoShift(genEnd, 7),
  }
  datesOpen.value = true
}

async function saveDates() {
  if (dateError.value) return
  datesSaving.value = true
  const ok = datesMode.value === 'edit'
    ? await wizard.updateDates(dateForm.value.start, dateForm.value.end)
    : await wizard.startNextReport(dateForm.value.start, dateForm.value.end)
  datesSaving.value = false
  if (ok) datesOpen.value = false
}

// ?step= is the URL state (TasksView pattern) — shareable + back-button friendly
watch(
  () => state.step,
  (n) => router.replace({ query: { ...route.query, step: String(n) } }),
)

function onStepClick(n: number) {
  wizard.go(n)
  if (n === 4) wizard.refreshGate()
}

onMounted(async () => {
  await wizard.load(String(route.params.projectId))
  if (state.project) ui.setTitle(state.project.name)
  const q = Number(route.query.step)
  if (q >= 1 && q <= 5 && q <= state.unlocked) state.step = q
  // No explicit step + the week's report already generated → land on the
  // finished state (PDF + email draft), not back at the sync step.
  else if (state.report?.status === 'generated') state.step = 5
})

onUnmounted(() => ui.setTitle(null))
</script>

<template>
  <AppLayout>
  <div class="wcr-report">
    <div v-if="state.error" class="banner-error" role="alert">{{ state.error }}</div>

    <template v-else-if="state.project">
      <div class="report-head">
        <RouterLink :to="{ name: 'wcr-projects' }" class="back-link">
          <ArrowLeft class="back-ic" aria-hidden="true" />All projects
        </RouterLink>
        <p class="weekline">
          Week of <b>{{ weekStart }}</b> thru <b>{{ fmtLong(wizard.weekEnding()) }}</b>
          <button
            v-if="state.report && state.report.status !== 'generated'"
            type="button"
            class="dates-edit"
            aria-label="Edit report dates"
            @click="openDates"
          >
            <Pencil class="dates-edit-ic" aria-hidden="true" /> Edit dates
          </button>
          <!-- Generated = dates locked; the forward path is the NEXT report -->
          <button
            v-else-if="state.report"
            type="button"
            class="dates-edit"
            aria-label="Start the next report"
            @click="openNextReport"
          >
            <Plus class="dates-edit-ic" aria-hidden="true" /> Start next report
          </button>
          · client{{ state.project.clients.length > 1 ? 's' : '' }}:
          <b>{{ state.project.clients.map((c) => c.name || c.email).join(' · ') || '—' }}</b>
        </p>
        <button type="button" class="edit-link" @click="settingsOpen = true">
          <Settings2 class="edit-ic" aria-hidden="true" />Edit project
        </button>
      </div>

      <div class="stepper" role="tablist" aria-label="Report steps">
        <button
          v-for="(label, i) in STEPS"
          :key="i"
          type="button"
          class="step"
          :class="{ 'step--now': state.step === i + 1, 'step--done': state.step > i + 1 }"
          :disabled="i + 1 > state.unlocked"
          :aria-selected="state.step === i + 1"
          role="tab"
          @click="onStepClick(i + 1)"
        >
          <span class="step-n label">Step {{ i + 1 }}</span>
          <span class="step-t">{{ label }}</span>
        </button>
      </div>

      <StepUpload v-if="state.step === 1" />
      <StepReview v-else-if="state.step === 2" />
      <StepNotes v-else-if="state.step === 3" />
      <StepGate v-else-if="state.step === 4" />
      <StepGenerate v-else-if="state.step === 5" />

      <WcrHistory />

      <ProjectSettingsDialog v-model:open="settingsOpen" />

      <Dialog
        v-model:open="datesOpen"
        :title="datesMode === 'edit' ? 'Report dates' : 'Start the next report'"
        :description="datesMode === 'edit'
          ? 'This report covers the period below. Unusual dates (not ending Friday, gaps, overlaps) show a warning on the gate step but never block.'
          : 'This week\'s report is generated and its dates are locked. Pick the period the next report covers — it starts right after the generated one by default.'"
        :width="420"
      >
        <div class="dates-grid">
          <label class="dates-field">
            <span class="label">From</span>
            <input v-model="dateForm.start" type="date" class="dates-input" />
          </label>
          <label class="dates-field">
            <span class="label">Thru</span>
            <input v-model="dateForm.end" type="date" class="dates-input" />
          </label>
        </div>
        <p v-if="dateError" class="dates-error" role="alert">{{ dateError }}</p>
        <template #footer>
          <AppButton variant="ghost" @click="datesOpen = false">Cancel</AppButton>
          <AppButton :disabled="!!dateError" :loading="datesSaving" @click="saveDates">
            {{ datesMode === 'edit' ? 'Save dates' : 'Start report' }}
          </AppButton>
        </template>
      </Dialog>
    </template>
  </div>
  </AppLayout>
</template>

<style scoped>
.wcr-report {
  max-width: var(--content-max-width, 960px);
}
.report-head {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  margin-bottom: var(--space-4);
  flex-wrap: wrap;
}
.back-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-family: var(--font-ui);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  color: var(--text-muted);
  text-decoration: none;
  padding: 4px 10px 4px 6px;
  margin-left: -6px;
  border-radius: var(--radius-sm);
  transition: color var(--dur-fast) var(--ease-standard),
    background var(--dur-fast) var(--ease-standard);
}
.back-link:hover {
  color: var(--text-strong);
  background: var(--neutral-100);
}
.back-ic {
  width: 14px;
  height: 14px;
}
.weekline {
  font: var(--text-caption);
  color: var(--text-muted);
}
.weekline b {
  color: var(--text-strong);
  font-weight: var(--fw-semibold);
}
.edit-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-left: auto;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--surface-card);
  padding: 4px 10px;
  font-family: var(--font-ui);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  color: var(--text-muted);
  cursor: pointer;
  transition: color var(--dur-fast) var(--ease-standard),
    border-color var(--dur-fast) var(--ease-standard);
}
.edit-link:hover {
  color: var(--orange-500);
  border-color: var(--orange-500);
}
.edit-ic {
  width: 14px;
  height: 14px;
}
.dates-edit {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin: 0 var(--space-2);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--surface-card);
  padding: 1px 8px;
  font-family: var(--font-ui);
  font-size: var(--fs-3xs);
  font-weight: var(--fw-semibold);
  color: var(--text-muted);
  cursor: pointer;
  transition: color var(--dur-fast) var(--ease-standard),
    border-color var(--dur-fast) var(--ease-standard);
}
.dates-edit:hover {
  color: var(--orange-500);
  border-color: var(--orange-500);
}
.dates-edit-ic {
  width: 11px;
  height: 11px;
}
.dates-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
}
.dates-field {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
.dates-input {
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--surface-card);
  padding: 8px 10px;
  font: var(--text-body);
  color: var(--text-strong);
}
.dates-input:focus-visible {
  outline: 2px solid var(--orange-500);
  outline-offset: 1px;
}
.dates-error {
  font: var(--text-caption);
  color: var(--color-danger, #b3261e);
  margin-top: var(--space-2);
}

.stepper {
  display: flex;
  gap: var(--space-2);
  margin-bottom: var(--space-5);
}
.step {
  flex: 1;
  text-align: left;
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-top: 4px solid var(--border-subtle);
  border-radius: 0 0 var(--radius-md) var(--radius-md);
  padding: var(--space-2) var(--space-3) var(--space-3);
  cursor: pointer;
  box-shadow: var(--shadow-sm);
  transition: box-shadow var(--dur-fast) var(--ease-standard);
}
.step:not(:disabled):hover {
  box-shadow: var(--shadow-md);
}
.step:disabled {
  opacity: 0.55;
  cursor: default;
}
.step--done {
  border-top-color: var(--green-500);
}
.step--now {
  border-top-color: var(--orange-500);
}
.step-n {
  display: block;
  font-size: 10px;
}
.step-t {
  display: block;
  font-family: var(--font-ui);
  font-weight: var(--fw-semibold);
  font-size: var(--fs-xs);
  letter-spacing: var(--ls-snug);
  margin-top: 2px;
}
.step--now .step-t {
  color: var(--orange-500);
}
@media (max-width: 760px) {
  /* Horizontal scroll strip — no orphan wrap rows; active step stays findable */
  .stepper {
    overflow-x: auto;
    scrollbar-width: none;
    margin-inline: calc(-1 * var(--space-4));
    padding-inline: var(--space-4);
  }
  .stepper::-webkit-scrollbar {
    display: none;
  }
  .step {
    flex: none;
    min-width: 148px;
  }
}
</style>
