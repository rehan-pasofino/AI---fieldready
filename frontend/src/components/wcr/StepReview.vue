<script setup lang="ts">
import { ArrowRight, CalendarArrowUp, ListChecks, Milestone } from 'lucide-vue-next'
import { computed, inject } from 'vue'

import AppButton from '../ui/AppButton.vue'
import AppCard from '../ui/AppCard.vue'
import Badge from '../ui/Badge.vue'
import WcrTaskLines from './WcrTaskLines.vue'
import { WCR_WIZARD } from './wcrReport'
import { fmtShort } from '../../lib/wcr'

const wizard = inject(WCR_WIZARD)!
const { state } = wizard

interface MsRow {
  label: string
  taskId: number | null // null = manual milestone (no schedule task)
  orig: string | null
  sched: string | null
  actual: string | null
  moved: number
  missing: boolean
}

const msRows = computed<MsRow[]>(() => {
  const byId = new Map(state.tasks.map((t) => [t.id, t]))
  const actuals = state.project?.milestone_actuals ?? {}
  return (state.project?.milestone_tags ?? []).map((tag) => {
    const task = tag.task_id !== null ? byId.get(tag.task_id) : undefined
    const orig = tag.orig_date
    // A manual milestone's typed date IS its scheduled date
    const sched = task?.finish ?? (tag.task_id === null ? orig : null)
    const actual = actuals[String(tag.task_id)] ?? null
    const moved =
      orig && sched && !actual
        ? Math.round((Date.parse(sched) - Date.parse(orig)) / 86400000)
        : 0
    return {
      label: tag.label, taskId: tag.task_id, orig, sched, actual, moved,
      missing: tag.task_id !== null && !task,
    }
  })
})

type LineKey = 'current_week' | 'upcoming_week'

async function toggle(key: LineKey, i: number, checked: boolean) {
  const lines = [...(state.report?.[key] ?? [])]
  lines[i] = { ...lines[i], checked }
  await wizard.saveLines(key, lines)
}

async function remove(key: LineKey, i: number) {
  let lines = [...(state.report?.[key] ?? [])]
  if (lines[i].source === 'user') lines = lines.filter((_, idx) => idx !== i)
  else lines[i] = { ...lines[i], removed: true } // tombstone — survives re-sync
  await wizard.saveLines(key, lines)
}

async function add(key: LineKey, text: string) {
  const lines = [
    ...(state.report?.[key] ?? []),
    { text, source: 'user' as const, checked: true, removed: false },
  ]
  await wizard.saveLines(key, lines)
}
</script>

<template>
  <div>
    <AppCard class="review-card">
      <h2 class="card-title">
        <Milestone class="title-ic" aria-hidden="true" />
        Milestones
        <Badge tone="info" size="sm">Pointers — never retyped</Badge>
      </h2>
      <p class="card-sub">
        Each milestone points at a schedule task by ID; dates refresh from every sync.
        A moved milestone shows its old date struck through — the report can no longer
        contradict the schedule behind it.
      </p>
      <div class="table-wrap">
        <table class="ms-table">
          <thead>
            <tr>
              <th>Milestone</th><th>Linked task</th><th>Orig. sched</th>
              <th>Sched + delays</th><th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in msRows" :key="m.taskId ?? `manual-${m.label}`">
              <td>{{ m.label }}</td>
              <td>
                <span v-if="m.taskId !== null" class="taskref">Task #{{ m.taskId }}</span>
                <span v-else class="taskref">Manual date</span>
              </td>
              <td>{{ fmtShort(m.orig) }}</td>
              <td>
                <template v-if="m.actual"><b>{{ fmtShort(m.actual) }}</b></template>
                <template v-else-if="m.moved > 0">
                  <s class="old-date">{{ fmtShort(m.orig) }}</s>
                  <b class="moved-date">{{ fmtShort(m.sched) }}</b>
                </template>
                <template v-else><b>{{ fmtShort(m.sched) }}</b></template>
              </td>
              <td class="pill-cell">
                <Badge v-if="m.actual" tone="success" size="sm">Complete</Badge>
                <Badge v-else-if="m.missing" tone="danger" size="sm">Task missing</Badge>
                <Badge v-else-if="m.moved > 0" tone="warning" size="sm">Moved +{{ m.moved }}d</Badge>
                <Badge v-else tone="neutral" size="sm">On plan</Badge>
              </td>
            </tr>
            <tr v-if="msRows.length === 0">
              <td colspan="5" class="empty-cell">No milestones tagged yet — tag them in Step 1.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </AppCard>

    <AppCard class="review-card">
      <WcrTaskLines
        title="Current week tasks"
        :icon="ListChecks"
        badge="Pre-filled — edit, add, remove"
        sub="Seeded from the schedule for the report week. Untick what didn't happen, remove what shouldn't print, add field work the schedule doesn't know about."
        :lines="state.report?.current_week ?? []"
        placeholder="Add a task the schedule doesn't have — e.g. 'Touch up paint at reception'"
        @toggle="(i, c) => toggle('current_week', i, c)"
        @remove="(i) => remove('current_week', i)"
        @add="(t) => add('current_week', t)"
      />
    </AppCard>

    <AppCard class="review-card">
      <WcrTaskLines
        title="Upcoming week"
        :icon="CalendarArrowUp"
        badge="Lookahead — edit, add, remove"
        :lines="state.report?.upcoming_week ?? []"
        placeholder="Add an upcoming item — e.g. 'Confirm OFCI fixture delivery'"
        @toggle="(i, c) => toggle('upcoming_week', i, c)"
        @remove="(i) => remove('upcoming_week', i)"
        @add="(t) => add('upcoming_week', t)"
      />
    </AppCard>

    <AppButton @click="wizard.go(3)">
      Looks right — add field notes <ArrowRight class="btn-ic" aria-hidden="true" />
    </AppButton>
  </div>
</template>

<style scoped>
.review-card {
  margin-bottom: var(--space-4);
}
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
.table-wrap {
  overflow-x: auto;
}
.ms-table {
  width: 100%;
  border-collapse: collapse;
  margin-top: var(--space-3);
  font: var(--text-caption);
}
.ms-table th {
  font-family: var(--font-ui);
  font-size: var(--fs-3xs);
  letter-spacing: var(--ls-wide);
  text-transform: uppercase;
  color: var(--text-muted);
  text-align: left;
  padding: 0 var(--space-3) var(--space-2);
  border-bottom: 1.5px solid var(--border-subtle);
  font-weight: var(--fw-semibold);
}
.ms-table td {
  padding: var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
  vertical-align: middle;
}
.ms-table tr:last-child td {
  border-bottom: none;
}
.taskref {
  font-family: var(--font-ui);
  font-size: var(--fs-3xs);
  font-weight: var(--fw-semibold);
  background: var(--neutral-100);
  color: var(--navy-700);
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  white-space: nowrap;
}
.old-date {
  color: var(--text-faint);
  margin-right: var(--space-2);
  font-size: var(--fs-2xs);
}
.moved-date {
  color: var(--orange-600);
}
.pill-cell {
  text-align: right;
  white-space: nowrap;
}
.empty-cell {
  color: var(--text-muted);
  font: var(--text-caption);
}
.btn-ic {
  width: 16px;
  height: 16px;
}
</style>
