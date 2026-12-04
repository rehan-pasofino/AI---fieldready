<script setup lang="ts">
import { ArrowRight, CalendarSync, Loader2, Pencil, Trash2, TriangleAlert, Upload } from 'lucide-vue-next'
import { computed, inject, ref, watch } from 'vue'

import AppButton from '../ui/AppButton.vue'
import AppCard from '../ui/AppCard.vue'
import Badge from '../ui/Badge.vue'
import MilestonePicker from './MilestonePicker.vue'
import { WCR_WIZARD } from './wcrReport'
import { fmtShort } from '../../lib/wcr'

const wizard = inject(WCR_WIZARD)!
const { state } = wizard

const dragOver = ref(false)
const fileInput = ref<HTMLInputElement | null>(null)
const editingMilestones = ref(false)

const sync = computed(() => state.project?.latest_sync ?? null)
const needsMilestones = computed(
  () => state.tasks.length > 0 && (state.project?.milestone_tags.length ?? 0) === 0,
)
// Hard requirement: no Turnover milestone = the wizard stays on step 1
const turnoverMissing = computed(
  () =>
    !!sync.value &&
    (state.project?.milestone_tags.length ?? 0) > 0 &&
    !wizard.hasTurnover(),
)
const showPicker = computed(
  () => needsMilestones.value || turnoverMissing.value || editingMilestones.value,
)
// A successful save refreshes the project's tags — close the edit mode
watch(
  () => state.project?.milestone_tags,
  () => {
    editingMilestones.value = false
  },
)

function onDrop(e: DragEvent) {
  dragOver.value = false
  const file = e.dataTransfer?.files?.[0]
  if (file) wizard.syncSchedule(file)
}
function onPick(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (file) wizard.syncSchedule(file)
}

// Undo a bad upload: two-click confirm, then the project falls back to the
// previous sync (or 'needs setup') ready for the corrected file.
const confirmRemove = ref(false)
watch(sync, () => {
  confirmRemove.value = false
})
async function removeSchedule() {
  if (!confirmRemove.value) {
    confirmRemove.value = true
    return
  }
  confirmRemove.value = false
  await wizard.removeSync()
}
</script>

<template>
  <div>
    <AppCard>
      <h2 class="card-title">
        <CalendarSync class="title-ic" aria-hidden="true" />
        This week's schedule
        <Badge tone="info" size="sm">Synced — nothing retyped</Badge>
      </h2>
      <p class="card-sub">
        Drop the MS Project file. Milestones, task lists, and the schedule table all
        derive from it.
      </p>

      <!-- Already synced: the common Friday case leads with the facts -->
      <dl v-if="sync" class="sync-stats">
        <div class="stat">
          <dt class="label">Schedule file</dt>
          <!-- title = full name on hover; the cell ellipsizes long filenames -->
          <dd class="stat-v stat-v--file" :title="sync.filename">
            <span class="file-name">{{ sync.filename }}</span>
            <button
              type="button"
              class="stat-edit"
              :class="{ 'stat-edit--danger': confirmRemove }"
              :disabled="state.busy"
              :aria-label="confirmRemove ? 'Confirm — remove this schedule file' : 'Remove this schedule file'"
              @click="removeSchedule"
            >
              <Trash2 class="stat-edit-ic" aria-hidden="true" />
              {{ confirmRemove ? 'Confirm remove' : 'Remove' }}
            </button>
          </dd>
        </div>
        <div class="stat">
          <dt class="label">Tasks</dt>
          <dd class="stat-v">{{ sync.n_tasks }}</dd>
        </div>
        <div class="stat">
          <dt class="label">Complete</dt>
          <dd class="stat-v">{{ sync.n_done }}</dd>
        </div>
        <div class="stat">
          <dt class="label">Milestones</dt>
          <dd class="stat-v">
            {{ state.project?.milestone_tags.length ?? 0 }} tagged
            <button
              v-if="(state.project?.milestone_tags.length ?? 0) > 0"
              type="button"
              class="stat-edit"
              aria-label="Edit milestones"
              @click="editingMilestones = !editingMilestones"
            >
              <Pencil class="stat-edit-ic" aria-hidden="true" /> Edit
            </button>
          </dd>
        </div>
        <div v-if="sync.is_baseline" class="stat">
          <dt class="label">Baseline</dt>
          <dd class="stat-v">Snapshot stored</dd>
        </div>
      </dl>

      <div
        class="drop"
        :class="{ 'drop--over': dragOver, 'drop--compact': !!sync }"
        @dragover.prevent="dragOver = true"
        @dragleave="dragOver = false"
        @drop.prevent="onDrop"
      >
        <p class="drop-big">{{ sync ? 'Re-sync the schedule' : 'Pull schedule for this project' }}</p>
        <p class="drop-fmt">drop an .mpp / MSPDI .xml here, or</p>
        <!-- Always primary — the weekly action must be unmissable (user call) -->
        <AppButton :disabled="state.busy" @click="fileInput?.click()">
          <Loader2 v-if="state.busy" class="btn-ic spin" aria-hidden="true" />
          <Upload v-else class="btn-ic" aria-hidden="true" />
          {{ state.busy ? 'Reading schedule…' : 'Choose schedule file' }}
        </AppButton>
        <input
          ref="fileInput"
          type="file"
          accept=".mpp,.xml,.mpx"
          class="visually-hidden"
          @change="onPick"
        />
      </div>

      <ul v-if="state.lastSync" class="parse" aria-live="polite">
        <li><span class="dot dot--ok" />{{ state.lastSync.n_tasks }} tasks read ·
          {{ state.lastSync.n_done }} complete ·
          {{ state.lastSync.n_tasks - state.lastSync.n_done }} remaining</li>
        <li><span class="dot dot--ok" />Current-week and upcoming-week task lists computed</li>
        <li v-for="m in state.lastSync.moved_milestones" :key="m.label">
          <span class="dot dot--move" /><b>{{ m.label }}</b>&nbsp;moved
          {{ m.days > 0 ? '+' : '' }}{{ m.days }} days ({{ fmtShort(m.from) }} →
          {{ fmtShort(m.to) }}) — flagged for the gate
        </li>
        <li v-for="s in state.lastSync.stale_summaries" :key="s.id">
          <span class="dot dot--warn" />Stale rollup in the file: “{{ s.name }}” says
          {{ fmtShort(s.finish) }} but its work runs to {{ fmtShort(s.should_be) }}
        </li>
      </ul>

      <div v-if="turnoverMissing" class="turnover-warn" role="alert">
        <TriangleAlert class="warn-ic" aria-hidden="true" />
        <div>
          <p class="warn-title">No Turnover date found</p>
          <p class="warn-sub">
            The schedule has no milestone labeled “Turnover”, and the report is
            built around that date. Tag the task that represents Turnover below —
            or add it as a manual milestone with the date typed in. The next steps
            stay locked until it's set.
          </p>
        </div>
      </div>

      <MilestonePicker v-if="showPicker" :key="state.project?.milestone_tags.length ?? 0" />

      <div v-if="state.unlocked >= 2" class="next-row">
        <AppButton @click="wizard.go(2)">
          Review what changed <ArrowRight class="btn-ic" aria-hidden="true" />
        </AppButton>
      </div>
    </AppCard>
  </div>
</template>

<style scoped>
.card-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  font-family: var(--font-ui);
  font-size: var(--fs-lg);
  font-weight: var(--fw-bold);
  letter-spacing: var(--ls-snug);
}
.title-ic {
  width: 18px;
  height: 18px;
  color: var(--navy-700);
}
.card-sub {
  font: var(--text-caption);
  color: var(--text-muted);
  margin-top: var(--space-2);
  line-height: 1.55;
}
.sync-stats {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-top: var(--space-4);
}
.stat {
  background: var(--surface-app);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: var(--space-2) var(--space-4);
  min-width: 0;
}
.stat-v {
  font-family: var(--font-ui);
  font-weight: var(--fw-semibold);
  font-size: var(--fs-sm);
  margin-top: 2px;
  font-variant-numeric: tabular-nums;
}
.stat-v--file {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  max-width: 340px;
}
.file-name {
  max-width: 260px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.stat-edit--danger {
  color: var(--color-danger, #b3261e);
  border-color: currentColor;
}

.drop {
  border: 2px dashed var(--border-default);
  border-radius: var(--radius-lg);
  padding: var(--space-7) var(--space-5);
  text-align: center;
  margin-top: var(--space-4);
  background: var(--surface-app);
  transition: border-color var(--dur-fast) var(--ease-standard),
    background var(--dur-fast) var(--ease-standard);
}
.drop--compact {
  padding: var(--space-5) var(--space-6);
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-3) var(--space-5);
  flex-wrap: wrap;
}
.drop--compact .drop-fmt {
  margin: 0;
  line-height: var(--lh-normal);
}
.drop--compact .drop-big {
  display: none;
}
.drop--over {
  border-color: var(--orange-500);
  background: var(--surface-accent-soft);
}
.drop-big {
  font-family: var(--font-ui);
  font-weight: var(--fw-semibold);
}
.drop-fmt {
  font: var(--text-caption);
  color: var(--text-muted);
  margin: var(--space-2) 0 var(--space-4);
}
.btn-ic {
  width: 16px;
  height: 16px;
}
.spin {
  animation: spin 1s linear infinite;
}
@keyframes spin {
  to { transform: rotate(360deg); }
}
.parse {
  list-style: none;
  margin-top: var(--space-3);
}
.parse li {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  font: var(--text-caption);
  padding: var(--space-2) 0;
  border-bottom: 1px dashed var(--border-subtle);
}
.parse li:last-child {
  border-bottom: none;
}
.dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  flex: none;
}
.dot--ok { background: var(--green-500); }
.dot--move { background: var(--orange-500); }
.dot--warn { background: var(--amber-500); }
.next-row {
  margin-top: var(--space-4);
}
.stat-edit {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-left: var(--space-2);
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
.stat-edit:hover {
  color: var(--orange-500);
  border-color: var(--orange-500);
}
.stat-edit-ic {
  width: 11px;
  height: 11px;
}
.turnover-warn {
  display: flex;
  gap: var(--space-3);
  align-items: flex-start;
  margin-top: var(--space-4);
  padding: var(--space-3) var(--space-4);
  background: var(--surface-card);
  border: 1px solid var(--border-subtle);
  border-left: 4px solid var(--red-500);
  border-radius: var(--radius-md);
}
.warn-ic {
  width: 18px;
  height: 18px;
  color: var(--red-500);
  flex: none;
  margin-top: 2px;
}
.warn-title {
  font-family: var(--font-ui);
  font-weight: var(--fw-bold);
  font-size: var(--fs-sm);
}
.warn-sub {
  font: var(--text-caption);
  color: var(--text-muted);
  margin-top: 2px;
  line-height: 1.55;
}
</style>
