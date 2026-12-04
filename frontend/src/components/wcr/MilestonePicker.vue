<script setup lang="ts">
import { Milestone, Plus } from 'lucide-vue-next'
import { inject, reactive, watch } from 'vue'

import AppButton from '../ui/AppButton.vue'
import Badge from '../ui/Badge.vue'
import { WCR_WIZARD } from './wcrReport'
import { fmtShort } from '../../lib/wcr'
import { useToastStore } from '../../stores/toasts'

const wizard = inject(WCR_WIZARD)!
const { state } = wizard
const toasts = useToastStore()

// Seed from the project's existing tags so the picker re-opens as an editor
const existing = new Map(
  (state.project?.milestone_tags ?? [])
    .filter((t) => t.task_id !== null)
    .map((t) => [t.task_id as number, t]),
)
const picks = reactive<Record<number, { on: boolean; label: string; orig: string }>>({})
// Seed rows for every task, and RE-seed when tasks arrive after mount — the
// picker can open (turnover prompt) while the wizard's task fetch is still in
// flight, and an unseeded row would crash the template. In-progress edits on
// already-seeded rows are kept.
watch(
  () => state.tasks,
  () => {
    for (const t of state.tasks) {
      if (t.is_summary || picks[t.id]) continue
      const tag = existing.get(t.id)
      picks[t.id] = {
        on: !!tag,
        label: tag?.label ?? t.name,
        orig: tag?.orig_date ?? '',
      }
    }
  },
  { immediate: true },
)

// Manual milestones — dates the schedule file doesn't carry (e.g. Turnover)
const manual = reactive(
  (state.project?.milestone_tags ?? [])
    .filter((t) => t.task_id === null)
    .map((t) => ({ label: t.label, date: t.orig_date ?? '' })),
)
function addManual(label = '') {
  manual.push({ label, date: '' })
}
function removeManual(i: number) {
  manual.splice(i, 1)
}

async function save() {
  const tags: { task_id: number | null; label: string; orig_date?: string | null }[] =
    Object.entries(picks)
      .filter(([, p]) => p.on)
      .map(([id, p]) => ({
        task_id: Number(id),
        label: p.label.trim() || 'Milestone',
        orig_date: p.orig.trim() || null,
      }))
  for (const m of manual) {
    if (!m.label.trim()) continue
    if (!m.date) {
      toasts.error(`Manual milestone “${m.label.trim()}” needs a date`)
      return
    }
    tags.push({ task_id: null, label: m.label.trim(), orig_date: m.date })
  }
  if (!tags.length) {
    toasts.error('Pick at least one milestone task')
    return
  }
  await wizard.saveMilestones(tags)
}
</script>

<template>
  <section class="ms-setup">
    <h3 class="ms-title">
      <Milestone class="title-ic" aria-hidden="true" />
      {{ (state.project?.milestone_tags.length ?? 0) ? 'Edit the milestones' : 'Tag the milestones' }}
      <Badge tone="success" size="sm">Dates refresh every sync</Badge>
    </h3>
    <p class="ms-sub">
      Pick the 6–7 tasks the client watches. Their dates become pointers — the report
      can never again contradict the schedule. “Orig. Sched” freezes from the baseline
      schedule (upload the contract schedule in Project settings; the first sync
      stands in until then). Edit it per row only when it must deliberately differ.
    </p>
    <div class="ms-pick" role="group" aria-label="Schedule tasks">
      <div
        v-for="t in state.tasks"
        :key="t.id"
        class="ms-row"
        :class="{ 'ms-row--summary': t.is_summary }"
      >
        <input
          v-if="!t.is_summary"
          :id="`mst-${t.id}`"
          v-model="picks[t.id].on"
          type="checkbox"
        />
        <span v-else class="ms-spacer" />
        <label :for="`mst-${t.id}`" class="ms-id">#{{ t.id }}</label>
        <label :for="`mst-${t.id}`" class="ms-name">{{ t.name }}</label>
        <span class="ms-fin">{{ fmtShort(t.finish) }}</span>
        <template v-if="!t.is_summary && picks[t.id].on">
          <input
            v-model="picks[t.id].label"
            type="text"
            class="ms-label-input"
            aria-label="Milestone label"
          />
          <input
            v-model="picks[t.id].orig"
            type="date"
            class="ms-date-input"
            aria-label="Original scheduled date"
            title="Orig. Sched — leave empty to keep the frozen baseline date"
          />
        </template>
      </div>
    </div>

    <div class="ms-manual">
      <p class="label">Manual milestones</p>
      <p class="ms-sub ms-sub--tight">
        For dates the schedule file doesn't carry — e.g. a Turnover date that has
        no task. Typed date = its scheduled date on the report.
      </p>
      <div v-for="(m, i) in manual" :key="i" class="ms-manual-row">
        <input
          v-model="m.label"
          type="text"
          class="ms-label-input ms-label-input--wide"
          placeholder="Turnover"
          aria-label="Manual milestone label"
        />
        <input v-model="m.date" type="date" class="ms-date-input" aria-label="Manual milestone date" />
        <AppButton variant="ghost" size="sm" :aria-label="`Remove manual milestone ${i + 1}`" @click="removeManual(i)">×</AppButton>
      </div>
      <AppButton variant="ghost" size="sm" class="ms-manual-add" @click="addManual()">
        <Plus class="btn-ic" aria-hidden="true" /> Add manual milestone
      </AppButton>
    </div>

    <div class="ms-actions">
      <AppButton @click="save">Save milestones</AppButton>
    </div>
  </section>
</template>

<style scoped>
.ms-setup {
  margin-top: var(--space-6);
}
.ms-title {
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
.ms-sub {
  font: var(--text-caption);
  color: var(--text-muted);
  margin-top: var(--space-2);
  line-height: 1.55;
}
.ms-sub--tight {
  margin-top: 2px;
  margin-bottom: var(--space-2);
}
.ms-pick {
  max-height: 340px;
  overflow-y: auto;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  margin-top: var(--space-3);
}
.ms-row {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  padding: var(--space-2) var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
  font: var(--text-caption);
  flex-wrap: wrap;
}
.ms-row:last-child {
  border-bottom: none;
}
.ms-row--summary {
  color: var(--text-faint);
  font-weight: var(--fw-semibold);
}
.ms-row input[type='checkbox'] {
  width: 16px;
  height: 16px;
  accent-color: var(--orange-500);
  flex: none;
}
.ms-spacer {
  width: 16px;
  flex: none;
}
.ms-id {
  font-family: var(--font-ui);
  font-size: var(--fs-3xs);
  color: var(--text-muted);
  width: 40px;
  flex: none;
}
.ms-name {
  flex: 1;
  min-width: 0;
}
.ms-fin {
  color: var(--text-muted);
  font-size: var(--fs-3xs);
  white-space: nowrap;
}
.ms-label-input,
.ms-date-input {
  padding: 4px 9px;
  font: var(--text-caption);
  border: 1.5px solid var(--border-default);
  border-radius: var(--radius-sm);
}
.ms-label-input {
  width: 160px;
}
.ms-label-input--wide {
  width: 220px;
}
.ms-label-input:focus,
.ms-date-input:focus {
  outline: none;
  border-color: var(--orange-500);
}
.ms-manual {
  margin-top: var(--space-4);
}
.ms-manual-row {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin-top: var(--space-2);
  flex-wrap: wrap;
}
.ms-manual-add {
  margin-top: var(--space-2);
}
.btn-ic {
  width: 14px;
  height: 14px;
}
.ms-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: var(--space-3);
}
@media (max-width: 640px) {
  .ms-label-input,
  .ms-label-input--wide {
    width: 120px;
  }
}
</style>
