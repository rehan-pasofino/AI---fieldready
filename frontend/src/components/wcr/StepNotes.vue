<script setup lang="ts">
import { ArrowRight, Camera, ClockAlert, FileDiff, PenLine, Pencil } from 'lucide-vue-next'
import { computed, inject, reactive, ref } from 'vue'

import AppButton from '../ui/AppButton.vue'
import AppCard from '../ui/AppCard.vue'
import AppSelect from '../ui/AppSelect.vue'
import Badge from '../ui/Badge.vue'
import Textarea from '../ui/Textarea.vue'
import { WCR_WIZARD } from './wcrReport'
import { wcrApi } from '../../lib/wcr'

const wizard = inject(WCR_WIZARD)!
const { state } = wizard

const narrative = ref(state.report?.narrative ?? '')
const nfcDraft = ref('')
const photoInput = ref<HTMLInputElement | null>(null)

const delayForm = reactive({ descr: '', dates: '', days: '', kind: 'other' })
const coForm = reactive({ descr: '', cost: '', approved: '' })
// Editing loads the row into the form; the submit button flips to "Save"
const editingDelayId = ref<string | null>(null)
const editingCoId = ref<string | null>(null)

const totals = computed(() => {
  const t = { weather: 0, other: 0 }
  for (const e of state.report?.delay_log ?? []) t[e.kind] += Number(e.days)
  return t
})
const delayLog = computed(() => state.report?.delay_log ?? [])
const coTotal = computed(() =>
  (state.report?.change_orders ?? []).reduce(
    (sum, c) => sum + (parseFloat(String(c.cost).replace(/,/g, '')) || 0), 0,
  ),
)

async function saveNarrative() {
  await wizard.patchDoc({ narrative: narrative.value })
}

async function nfcAdd() {
  const text = nfcDraft.value.trim()
  if (!text) return
  await wizard.patchDoc({
    needed_from_client: [...(state.report?.needed_from_client ?? []), { text, urgent: false }],
  })
  nfcDraft.value = ''
}
async function nfcUrgent(i: number, urgent: boolean) {
  const items = [...(state.report?.needed_from_client ?? [])]
  items[i] = { ...items[i], urgent }
  await wizard.patchDoc({ needed_from_client: items })
}
async function nfcRemove(i: number) {
  const items = (state.report?.needed_from_client ?? []).filter((_, idx) => idx !== i)
  await wizard.patchDoc({ needed_from_client: items })
}

function resetDelayForm() {
  Object.assign(delayForm, { descr: '', dates: '', days: '', kind: 'other' })
  editingDelayId.value = null
}

async function logDelay() {
  const days = parseInt(delayForm.days, 10)
  if (!delayForm.descr.trim() || !days) return
  const body = {
    descr: delayForm.descr, dates: delayForm.dates, days, kind: delayForm.kind,
  }
  const ok = editingDelayId.value
    ? await wizard.updateDelay(editingDelayId.value, body)
    : await wizard.addDelay(body)
  if (ok) resetDelayForm()
}

function editDelay(e: { id: string; desc: string; dates: string; days: number; kind: string }) {
  editingDelayId.value = e.id
  Object.assign(delayForm, {
    descr: e.desc, dates: e.dates, days: String(e.days), kind: e.kind,
  })
}

async function removeDelay(id: string) {
  await wizard.deleteDelay(id)
  if (editingDelayId.value === id) resetDelayForm()
}

function resetCoForm() {
  Object.assign(coForm, { descr: '', cost: '', approved: '' })
  editingCoId.value = null
}

async function addCO() {
  if (!coForm.descr.trim()) return
  const ok = editingCoId.value
    ? await wizard.updateChangeOrder(editingCoId.value, { ...coForm })
    : await wizard.addChangeOrder({ ...coForm })
  if (ok) resetCoForm()
}

function editCO(c: { id: string; desc: string; cost: string; approved: string }) {
  editingCoId.value = c.id
  Object.assign(coForm, { descr: c.desc, cost: c.cost, approved: c.approved })
}

async function removeCO(id: string) {
  await wizard.deleteChangeOrder(id)
  if (editingCoId.value === id) resetCoForm()
}

async function onPhotos(e: Event) {
  const files = (e.target as HTMLInputElement).files
  if (files?.length) await wizard.addPhotos(files)
  if (photoInput.value) photoInput.value.value = ''
}
</script>

<template>
  <div>
    <AppCard class="notes-card">
      <h2 class="card-title">
        <PenLine class="title-ic" aria-hidden="true" />
        Field narrative
        <Badge tone="accent" size="sm">Your words — the part software can't write</Badge>
      </h2>
      <Textarea
        v-model="narrative"
        label="Notes on current week"
        :rows="2"
        auto-grow
        @blur="saveNarrative"
      />
      <p class="label nfc-label">Needed from client</p>
      <ul class="nfc-list">
        <li v-for="(n, i) in state.report?.needed_from_client ?? []" :key="i" class="nfc-row">
          <input
            type="checkbox"
            :checked="n.urgent"
            title="Urgent — renders red on the report"
            @change="nfcUrgent(i, ($event.target as HTMLInputElement).checked)"
          />
          <span class="nfc-text" :class="{ 'nfc-text--urgent': n.urgent }">
            {{ n.text }}
            <span class="nfc-hint">{{ n.urgent ? 'urgent — renders red' : 'tick to mark urgent' }}</span>
          </span>
          <AppButton variant="ghost" size="sm" :aria-label="`Remove ${n.text}`" @click="nfcRemove(i)">×</AppButton>
        </li>
      </ul>
      <form class="add-row" @submit.prevent="nfcAdd">
        <input
          v-model="nfcDraft"
          type="text"
          class="add-input"
          placeholder="e.g. 'Decorative light fixtures (holding up final inspection)'"
          aria-label="Add a needed-from-client item"
        />
        <AppButton variant="ghost" size="sm" type="submit">+ Add</AppButton>
      </form>
    </AppCard>

    <AppCard class="notes-card">
      <h2 class="card-title">
        <ClockAlert class="title-ic" aria-hidden="true" />
        Delays this week
        <Badge tone="accent" size="sm">Goes into the permanent log</Badge>
      </h2>
      <p class="card-sub">
        Entries append to the project's delay log. The to-date tally is a SUM over that
        log — nobody ever types the total again.
      </p>
      <div class="tally">
        <div class="tally-total">
          <p class="label">Total delays to date</p>
          <p class="tally-num">
            {{ totals.weather + totals.other }}<span class="tally-unit">days</span>
          </p>
        </div>
        <p class="tally-breakdown">
          {{ totals.weather }} weather · {{ totals.other }} other —
          computed from the log below, never typed
        </p>
      </div>
      <table v-if="delayLog.length" class="mini-table">
        <thead><tr><th>Description</th><th>Dates</th><th>Days</th><th>Type</th><th>Week</th><th></th></tr></thead>
        <tbody>
          <tr v-for="e in delayLog" :key="e.id" :class="{ 'row--editing': e.id === editingDelayId }">
            <td>{{ e.desc }}</td><td>{{ e.dates }}</td><td>{{ e.days }}</td><td>{{ e.kind }}</td>
            <td>{{ e.week_ending === state.report?.week_ending ? 'this week' : e.week_ending }}</td>
            <td class="row-actions">
              <button type="button" class="row-btn" :aria-label="`Edit delay: ${e.desc}`" @click="editDelay(e)">
                <Pencil class="row-ic" aria-hidden="true" />
              </button>
              <button type="button" class="row-btn row-btn--danger" :aria-label="`Remove delay: ${e.desc}`" @click="removeDelay(e.id)">×</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p class="label form-label">{{ editingDelayId ? 'Edit delay entry' : 'Log a delay' }}</p>
      <div class="delay-form">
        <input v-model="delayForm.descr" type="text" class="add-input" placeholder="Cause — e.g. OFCI light fixtures late" aria-label="Delay cause" />
        <input v-model="delayForm.dates" type="text" class="add-input dates" placeholder="8/14 – 8/19" aria-label="Delay dates" />
        <input v-model="delayForm.days" type="text" class="add-input days" placeholder="days" aria-label="Delay days" />
        <AppSelect v-model="delayForm.kind" :options="[{ value: 'other', label: 'other' }, { value: 'weather', label: 'weather' }]" aria-label="Delay type" />
        <AppButton variant="ghost" size="sm" @click="logDelay">{{ editingDelayId ? 'Save changes' : '+ Log' }}</AppButton>
        <AppButton v-if="editingDelayId" variant="ghost" size="sm" @click="resetDelayForm">Cancel</AppButton>
      </div>
      <p v-if="delayLog.length" class="edit-note">
        Edits and removals are recorded in the project's audit log.
      </p>
    </AppCard>

    <AppCard class="notes-card">
      <h2 class="card-title">
        <FileDiff class="title-ic" aria-hidden="true" />
        Change orders — approved
        <Badge tone="accent" size="sm">Manual for now — ACC sync later</Badge>
      </h2>
      <table v-if="state.report?.change_orders?.length" class="mini-table">
        <thead><tr><th>Description</th><th>Cost</th><th>Approved</th><th></th></tr></thead>
        <tbody>
          <tr v-for="c in state.report.change_orders" :key="c.id" :class="{ 'row--editing': c.id === editingCoId }">
            <td>{{ c.desc }}</td><td class="num">${{ c.cost }}</td><td>{{ c.approved }}</td>
            <td class="row-actions">
              <button type="button" class="row-btn" :aria-label="`Edit change order: ${c.desc}`" @click="editCO(c)">
                <Pencil class="row-ic" aria-hidden="true" />
              </button>
              <button type="button" class="row-btn row-btn--danger" :aria-label="`Remove change order: ${c.desc}`" @click="removeCO(c.id)">×</button>
            </td>
          </tr>
          <tr class="total-row">
            <td>Total approved</td>
            <td class="num">${{ coTotal.toLocaleString('en-US', { minimumFractionDigits: 2 }) }}</td>
            <td></td>
            <td></td>
          </tr>
        </tbody>
      </table>
      <p v-else class="card-sub">No approved change orders yet.</p>
      <p class="label form-label">{{ editingCoId ? 'Edit change order' : 'Add a change order' }}</p>
      <div class="delay-form">
        <input v-model="coForm.descr" type="text" class="add-input" placeholder="PCO 5.0 - …" aria-label="Change order description" />
        <input v-model="coForm.cost" type="text" class="add-input days" placeholder="1,250.00" aria-label="Cost" />
        <input v-model="coForm.approved" type="text" class="add-input dates" placeholder="8/18/2026" aria-label="Approved date" />
        <AppButton variant="ghost" size="sm" @click="addCO">{{ editingCoId ? 'Save changes' : '+ Add' }}</AppButton>
        <AppButton v-if="editingCoId" variant="ghost" size="sm" @click="resetCoForm">Cancel</AppButton>
      </div>
    </AppCard>

    <AppCard class="notes-card">
      <h2 class="card-title">
        <Camera class="title-ic" aria-hidden="true" />
        Photos
        <Badge tone="accent" size="sm">Auto-rotated &amp; sized — 4 per PDF page</Badge>
      </h2>
      <div class="photos">
        <figure v-for="(p, i) in state.report?.photos ?? []" :key="p.file" class="photo">
          <img :src="wcrApi.photoUrl(state.report!.id, p.file)" alt="" />
          <button type="button" class="photo-rm" :aria-label="`Remove photo ${i + 1}`" @click="wizard.removePhoto(i)">×</button>
        </figure>
        <button type="button" class="photo photo--add" @click="photoInput?.click()">
          + add photo
        </button>
      </div>
      <input
        ref="photoInput"
        type="file"
        accept="image/*"
        multiple
        class="visually-hidden"
        @change="onPhotos"
      />
    </AppCard>

    <AppButton @click="wizard.go(4); wizard.refreshGate()">
      Run the inspection gate <ArrowRight class="btn-ic" aria-hidden="true" />
    </AppButton>
  </div>
</template>

<style scoped>
.notes-card {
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
  margin-bottom: var(--space-3);
}
.title-ic {
  width: 18px;
  height: 18px;
  color: var(--navy-700);
}
.card-sub {
  font: var(--text-caption);
  color: var(--text-muted);
  margin-bottom: var(--space-3);
  line-height: 1.55;
}
.nfc-label {
  margin-top: var(--space-4);
}
.nfc-list {
  list-style: none;
  margin-top: var(--space-2);
}
.nfc-row {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-2) 0;
  border-bottom: 1px solid var(--border-subtle);
}
.nfc-row:last-child {
  border-bottom: none;
}
.nfc-row input[type='checkbox'] {
  width: 17px;
  height: 17px;
  margin-top: 2px;
  accent-color: var(--red-500);
  flex: none;
}
.nfc-text {
  flex: 1;
  font: var(--text-body);
}
.nfc-text--urgent {
  color: var(--red-500);
  font-weight: var(--fw-semibold);
}
.nfc-hint {
  font: var(--text-caption);
  color: var(--text-muted);
  font-weight: var(--fw-regular);
  margin-left: var(--space-2);
}
.add-row {
  display: flex;
  gap: var(--space-3);
  margin-top: var(--space-3);
}
.add-input {
  flex: 1;
  min-width: 0;
  font: var(--text-body);
  border: 1.5px solid var(--border-default);
  border-radius: var(--radius-md);
  padding: var(--space-2) var(--space-3);
}
.add-input:focus {
  outline: none;
  border-color: var(--orange-500);
}
.tally {
  display: flex;
  align-items: center;
  gap: var(--space-5);
  background: var(--surface-app);
  border: 1px solid var(--border-subtle);
  border-left: 4px solid var(--navy-700);
  border-radius: var(--radius-md);
  padding: var(--space-3) var(--space-5);
  margin-bottom: var(--space-4);
  flex-wrap: wrap;
}
.tally-total {
  flex: none;
}
.tally-num {
  font-family: var(--font-ui);
  font-size: var(--fs-2xl);
  font-weight: var(--fw-bold);
  color: var(--text-strong);
  line-height: var(--lh-tight);
  margin-top: 2px;
  font-variant-numeric: tabular-nums;
}
.tally-unit {
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  color: var(--text-muted);
  margin-left: 8px;
}
.tally-breakdown {
  font: var(--text-caption);
  color: var(--text-muted);
  max-width: 34ch;
}
.mini-table {
  width: 100%;
  border-collapse: collapse;
  margin-bottom: var(--space-3);
  font: var(--text-caption);
}
.mini-table th {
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
.mini-table td {
  padding: var(--space-2) var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
}
.mini-table .num {
  font-weight: var(--fw-semibold);
  white-space: nowrap;
}
.total-row td {
  font-weight: var(--fw-bold);
  border-top: 1.5px solid var(--navy-700);
  border-bottom: none;
}
.row--editing td {
  background: var(--surface-accent-soft);
}
.row-actions {
  white-space: nowrap;
  text-align: right;
}
.row-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--surface-card);
  color: var(--text-muted);
  cursor: pointer;
  margin-left: 4px;
  font-size: var(--fs-sm);
  line-height: 1;
  transition: color var(--dur-fast) var(--ease-standard),
    border-color var(--dur-fast) var(--ease-standard);
}
.row-btn:hover {
  color: var(--orange-500);
  border-color: var(--orange-500);
}
.row-btn--danger:hover {
  color: var(--red-500);
  border-color: var(--red-500);
}
.row-ic {
  width: 13px;
  height: 13px;
}
.edit-note {
  font: var(--text-caption);
  color: var(--text-faint);
  margin-top: var(--space-2);
}
.form-label {
  margin-bottom: var(--space-2);
}
.delay-form {
  display: flex;
  gap: var(--space-2);
  flex-wrap: wrap;
  align-items: center;
}
.delay-form .dates {
  flex: 0 1 130px;
}
.delay-form .days {
  flex: 0 1 90px;
}
.photos {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: var(--space-3);
}
.photo {
  position: relative;
  aspect-ratio: 4 / 3;
  border-radius: var(--radius-md);
  overflow: hidden;
  border: 1px solid var(--border-subtle);
  margin: 0;
}
.photo img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.photo-rm {
  position: absolute;
  top: 6px;
  right: 6px;
  width: 24px;
  height: 24px;
  border: none;
  border-radius: var(--radius-sm);
  background: rgba(8, 19, 51, 0.72);
  color: var(--white);
  font-size: var(--fs-sm);
  line-height: 1;
  cursor: pointer;
}
.photo--add {
  border: 2px dashed var(--border-default);
  background: var(--surface-app);
  color: var(--text-muted);
  font: var(--text-caption);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
}
.photo--add:hover {
  border-color: var(--orange-500);
  color: var(--orange-500);
}
.btn-ic {
  width: 16px;
  height: 16px;
}
@media (max-width: 640px) {
  .photos {
    grid-template-columns: repeat(2, 1fr);
  }
  .tally {
    gap: var(--space-5);
  }
}
</style>
