<script setup lang="ts">
import { Archive, Download, Eye, FileText } from 'lucide-vue-next'
import { computed, inject, onMounted, ref, watch } from 'vue'

import AppCard from '../ui/AppCard.vue'
import Badge from '../ui/Badge.vue'
import { WCR_WIZARD } from './wcrReport'
import { fmtShort, wcrApi, type WcrHistory } from '../../lib/wcr'
import { viewLinkTarget } from '../../lib/files'

const wizard = inject(WCR_WIZARD)!
const { state } = wizard

const history = ref<WcrHistory | null>(null)

const hasAnything = computed(
  () => (history.value?.reports.length ?? 0) + (history.value?.syncs.length ?? 0) > 0,
)

async function load() {
  if (!state.project) return
  const res = await wcrApi.getHistory(state.project.id)
  if (res.success && res.data) history.value = res.data
}

function fmtDateTime(iso: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
}

onMounted(load)
// A generate or a re-sync changes what history shows — refresh on either.
watch(() => [state.report?.status, state.lastSync?.sync_id], load)
</script>

<template>
  <AppCard v-if="hasAnything" class="history-card" padding="none">
    <header class="hist-head">
      <h2 class="card-title">
        <Archive class="title-ic" aria-hidden="true" />
        Project archive
      </h2>
      <p class="hist-sub">Every report and schedule this project has produced, kept.</p>
    </header>

    <section v-if="history!.reports.length">
      <p class="label group-label">Weekly reports</p>
      <ul class="rows">
        <li v-for="r in history!.reports" :key="r.id" class="row">
          <span class="row-ic-wrap"><FileText class="row-ic" aria-hidden="true" /></span>
          <div class="row-main">
            <p class="row-title">Week ending {{ fmtShort(r.week_ending) }}</p>
            <p class="row-meta">
              {{ r.status === 'generated'
                ? `Generated ${fmtDateTime(r.generated_at)}`
                : 'Draft — not generated yet' }}
            </p>
          </div>
          <div class="row-actions">
            <template v-for="v in r.pdf_files" :key="v">
              <a
                class="chip"
                :href="wcrApi.pdfUrl(r.id, v)"
                :target="viewLinkTarget()"
                rel="noopener"
              >
                <Eye class="chip-ic" aria-hidden="true" />
                {{ v === 'v1' ? 'Classic' : 'Redesigned' }}
              </a>
              <a
                class="chip chip--icon"
                :href="wcrApi.pdfUrl(r.id, v, false)"
                :aria-label="`Download the ${v === 'v1' ? 'classic' : 'redesigned'} PDF`"
                :title="`Download ${v === 'v1' ? 'Classic' : 'Redesigned'} PDF`"
              >
                <Download class="chip-ic" aria-hidden="true" />
              </a>
            </template>
            <Badge v-if="!r.pdf_files.length" tone="neutral" size="sm">No PDF yet</Badge>
          </div>
        </li>
      </ul>
    </section>

    <section v-if="history!.syncs.length">
      <p class="label group-label">Schedule uploads</p>
      <ul class="rows">
        <li v-for="s in history!.syncs" :key="s.id" class="row">
          <span class="row-ic-wrap"><FileText class="row-ic" aria-hidden="true" /></span>
          <div class="row-main">
            <p class="row-title row-title--file">
              {{ s.filename }}
              <Badge v-if="s.is_baseline" tone="info" size="sm">Baseline</Badge>
            </p>
            <p class="row-meta">
              Synced {{ fmtDateTime(s.synced_at) }} · {{ s.n_tasks }} tasks ·
              {{ s.source === 'mpp' ? 'MS Project' : 'MSPDI XML' }}
            </p>
          </div>
          <div class="row-actions">
            <a v-if="s.has_file" class="chip" :href="wcrApi.syncFileUrl(s.id)" download>
              <Download class="chip-ic" aria-hidden="true" />Download
            </a>
            <Badge v-else tone="neutral" size="sm">File not kept</Badge>
          </div>
        </li>
      </ul>
    </section>
  </AppCard>
</template>

<style scoped>
.history-card {
  margin-top: var(--space-5);
  overflow: hidden;
}
.hist-head {
  padding: var(--space-5) var(--space-5) var(--space-3);
}
.card-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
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
.hist-sub {
  font: var(--text-caption);
  color: var(--text-muted);
  margin-top: 2px;
}

.group-label {
  padding: var(--space-3) var(--space-5) var(--space-2);
  background: var(--surface-app);
  border-top: 1px solid var(--border-subtle);
  border-bottom: 1px solid var(--border-subtle);
}

.rows {
  list-style: none;
}
.row {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-3) var(--space-5);
  border-bottom: 1px solid var(--border-subtle);
  transition: background var(--dur-fast) var(--ease-standard);
}
.row:last-child {
  border-bottom: none;
}
.row:hover {
  background: var(--surface-app);
}
.row-ic-wrap {
  width: 36px;
  height: 36px;
  border-radius: var(--radius-md);
  background: var(--neutral-100);
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
}
.row-ic {
  width: 18px;
  height: 18px;
  color: var(--navy-700);
}
.row-main {
  flex: 1;
  min-width: 0;
}
.row-title {
  font-family: var(--font-ui);
  font-size: var(--fs-sm);
  font-weight: var(--fw-semibold);
  color: var(--text-strong);
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}
.row-title--file {
  word-break: break-all;
}
.row-meta {
  font: var(--text-caption);
  color: var(--text-muted);
  margin-top: 1px;
}
.row-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex: none;
  flex-wrap: wrap;
  justify-content: flex-end;
}

.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  min-height: 32px;
  border: 1.5px solid var(--border-default);
  border-radius: var(--radius-sm);
  font-family: var(--font-ui);
  font-size: var(--fs-2xs);
  font-weight: var(--fw-semibold);
  color: var(--text-strong);
  text-decoration: none;
  white-space: nowrap;
  transition: border-color var(--dur-fast) var(--ease-standard),
    color var(--dur-fast) var(--ease-standard),
    background var(--dur-fast) var(--ease-standard);
}
.chip:hover {
  border-color: var(--orange-500);
  color: var(--orange-500);
  background: var(--surface-accent-soft);
}
.chip--icon {
  padding: 6px 8px;
}
.chip-ic {
  width: 14px;
  height: 14px;
}

@media (max-width: 640px) {
  .row {
    flex-wrap: wrap;
  }
  .row-actions {
    width: 100%;
    justify-content: flex-start;
    padding-left: calc(36px + var(--space-4));
  }
}
</style>
