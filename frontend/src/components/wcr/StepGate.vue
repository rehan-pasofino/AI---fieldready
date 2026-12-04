<script setup lang="ts">
import { ShieldCheck } from 'lucide-vue-next'
import { computed, inject, onMounted, ref } from 'vue'

import AppButton from '../ui/AppButton.vue'
import AppCard from '../ui/AppCard.vue'
import AppInput from '../ui/AppInput.vue'
import Badge from '../ui/Badge.vue'
import Dialog from '../ui/Dialog.vue'
import { WCR_WIZARD } from './wcrReport'
import { fmtShort, type WcrGateCheck } from '../../lib/wcr'

const wizard = inject(WCR_WIZARD)!
const { state } = wizard

const overrideOpen = ref(false)
const overrideKey = ref('')
const overrideReason = ref('')

const unresolved = computed(() => state.gate?.unresolved ?? 0)

function markFor(check: WcrGateCheck): { cls: string; glyph: string } {
  if (check.status === 'pass') return { cls: 'gmark--pass', glyph: '✓' }
  if (check.status === 'fail') return { cls: 'gmark--fail', glyph: '✕' }
  return { cls: 'gmark--warn', glyph: '!' }
}

async function fixActual(check: WcrGateCheck) {
  if (!check.fix?.date || check.fix.task_id === undefined) return
  await wizard.recordActual(check.fix.task_id, check.fix.date)
  await wizard.refreshGate()
}

async function fixDelay(check: WcrGateCheck) {
  if (!check.fix) return
  const ok = await wizard.addDelay({
    descr: `${check.fix.label ?? 'Milestone'} slip — schedule delay`,
    dates: '',
    days: check.fix.days ?? 1,
    kind: 'other',
  })
  if (ok) await wizard.refreshGate()
}

function openOverride(key: string) {
  overrideKey.value = key
  overrideReason.value = ''
  overrideOpen.value = true
}

async function submitOverride() {
  if (!overrideReason.value.trim()) return
  await wizard.overrideCheck(overrideKey.value, overrideReason.value.trim())
  overrideOpen.value = false
}

function toGenerate() {
  wizard.unlockThrough(5)
  wizard.go(5)
}

onMounted(() => {
  if (!state.gate) wizard.refreshGate()
})
</script>

<template>
  <div>
    <AppCard
      class="gate-card"
      :class="{
        'gate-card--ok': state.gate && !state.gate.blocked,
        'gate-card--blocked': state.gate?.blocked,
      }"
    >
      <h2 class="card-title">
        <ShieldCheck class="title-ic" aria-hidden="true" />
        Inspection gate
        <Badge v-if="unresolved" tone="danger" solid size="sm">
          {{ unresolved }} to resolve
        </Badge>
        <Badge v-else-if="state.gate" tone="success" size="sm">All clear</Badge>
        <Badge tone="info" size="sm">Runs before any PDF exists</Badge>
      </h2>
      <p class="card-sub">
        The same checks a careful reader would make — run every time, in milliseconds.
        Nothing goes to a client while a check fails.
      </p>

      <ul v-if="state.gate" class="gate-list">
        <li v-for="check in state.gate.checks" :key="check.key" class="gitem">
          <span class="gmark" :class="markFor(check).cls" aria-hidden="true">
            {{ markFor(check).glyph }}
          </span>
          <div class="gitem-body">
            <p class="gt">{{ check.title }}</p>
            <p class="gd">{{ check.detail }}</p>
            <div v-if="check.status === 'fail'" class="fix-row">
              <AppButton
                v-if="check.fix?.type === 'confirm_actual'"
                size="sm"
                @click="fixActual(check)"
              >
                Confirm actual: {{ fmtShort(check.fix.date) }}
              </AppButton>
              <AppButton
                v-else-if="check.fix?.type === 'log_delay'"
                size="sm"
                @click="fixDelay(check)"
              >
                Log it: {{ check.fix.label }} slip — {{ check.fix.days }} days
              </AppButton>
              <AppButton
                v-else-if="check.fix?.type === 'tag_turnover'"
                size="sm"
                @click="wizard.go(1)"
              >
                Set the Turnover milestone in step 1
              </AppButton>
              <!-- turnover_missing is never overridable — the fix always exists -->
              <AppButton
                v-if="check.fix?.type !== 'tag_turnover'"
                variant="ghost"
                size="sm"
                @click="openOverride(check.key)"
              >
                Override with reason
              </AppButton>
            </div>
            <div v-else-if="check.status === 'overridden'" class="fix-row">
              <Badge tone="warning" size="sm">Overridden — {{ check.override_reason }}</Badge>
            </div>
          </div>
        </li>
      </ul>
    </AppCard>

    <AppButton :disabled="!state.gate || state.gate.blocked" @click="toGenerate">
      {{ unresolved
        ? `Resolve ${unresolved} item${unresolved === 1 ? '' : 's'} to generate`
        : 'Generate the report →' }}
    </AppButton>
    <p class="gate-note">
      In the old workbook these went to the client unnoticed — the real 8/14 Smile Point
      PDF told the client turnover was 8/12 while its own attached schedule said 8/26.
    </p>

    <Dialog
      v-model:open="overrideOpen"
      title="Override this check"
      description="The override and your reason are recorded on the report."
    >
      <AppInput v-model="overrideReason" label="Reason" placeholder="Why is it safe to ship anyway?" required />
      <template #footer>
        <AppButton variant="ghost" @click="overrideOpen = false">Cancel</AppButton>
        <AppButton :disabled="!overrideReason.trim()" @click="submitOverride">Record override</AppButton>
      </template>
    </Dialog>
  </div>
</template>

<style scoped>
.gate-card {
  border-left: 5px solid var(--border-default);
  margin-bottom: var(--space-4);
}
.gate-card--ok {
  border-left-color: var(--green-500);
}
.gate-card--blocked {
  border-left-color: var(--red-500);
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
.gate-list {
  list-style: none;
  margin-top: var(--space-3);
}
.gitem {
  display: flex;
  gap: var(--space-3);
  padding: var(--space-3) 0;
  border-bottom: 1px solid var(--border-subtle);
  align-items: flex-start;
}
.gitem:last-child {
  border-bottom: none;
}
.gmark {
  font-family: var(--font-ui);
  width: 27px;
  height: 27px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
  font-weight: var(--fw-bold);
  font-size: var(--fs-xs);
}
.gmark--pass {
  background: var(--green-100);
  color: var(--green-500);
}
.gmark--warn {
  background: var(--amber-100);
  color: #9a6d0a;
}
.gmark--fail {
  background: var(--red-100);
  color: var(--red-500);
}
.gitem-body {
  min-width: 0;
}
.gt {
  font-family: var(--font-ui);
  font-weight: var(--fw-semibold);
  font-size: var(--fs-sm);
}
.gd {
  font: var(--text-caption);
  color: var(--text-muted);
  margin-top: 3px;
  line-height: 1.55;
}
.fix-row {
  margin-top: var(--space-3);
  display: flex;
  gap: var(--space-3);
  flex-wrap: wrap;
  align-items: center;
}
.gate-note {
  font: var(--text-caption);
  color: var(--text-muted);
  margin-top: var(--space-3);
  max-width: 70ch;
}
</style>
