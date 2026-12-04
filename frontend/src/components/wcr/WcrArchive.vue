<script setup lang="ts">
import { Archive, Download, Eye, FileText } from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'

import AppButton from '../ui/AppButton.vue'
import AppCard from '../ui/AppCard.vue'
import Badge from '../ui/Badge.vue'
import { fmtShort, wcrApi, type WcrArchiveRow } from '../../lib/wcr'
import { viewLinkTarget } from '../../lib/files'

const PAGE_SIZE = 20

const rows = ref<WcrArchiveRow[]>([])
const total = ref(0)
const loadingMore = ref(false)

// Rows arrive week-desc from the server; group adjacent rows per send-week.
const weeks = computed(() => {
  const map = new Map<string, WcrArchiveRow[]>()
  for (const r of rows.value) {
    const list = map.get(r.week_ending) ?? []
    list.push(r)
    map.set(r.week_ending, list)
  }
  return [...map.entries()]
})

async function loadMore() {
  loadingMore.value = true
  const res = await wcrApi.listReports(PAGE_SIZE, rows.value.length)
  if (res.success && res.data) {
    rows.value = [...rows.value, ...res.data]
    total.value = res.meta?.total ?? rows.value.length
  }
  loadingMore.value = false
}

function fmtDateTime(iso: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
}

onMounted(loadMore)
</script>

<template>
  <AppCard v-if="rows.length" class="archive-card" padding="none">
    <header class="hist-head">
      <h2 class="card-title">
        <Archive class="title-ic" aria-hidden="true" />
        Report archive
        <Badge tone="neutral" size="sm">{{ total }}</Badge>
      </h2>
      <p class="hist-sub">Every weekly report across all projects, kept.</p>
    </header>

    <section v-for="[week, group] in weeks" :key="week">
      <p class="label group-label">Week ending {{ fmtShort(week) }}</p>
      <ul class="rows">
        <li v-for="r in group" :key="r.id" class="row">
          <span class="row-ic-wrap"><FileText class="row-ic" aria-hidden="true" /></span>
          <div class="row-main">
            <p class="row-title">{{ r.project_name }}</p>
            <p class="row-meta">
              {{ r.project_number }} ·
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

    <footer v-if="rows.length < total" class="archive-foot">
      <AppButton variant="secondary" size="sm" :loading="loadingMore" @click="loadMore">
        Load more
      </AppButton>
      <span class="archive-count">Showing {{ rows.length }} of {{ total }}</span>
    </footer>
  </AppCard>
</template>

<style scoped>
.archive-card {
  margin-top: var(--space-6);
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

.archive-foot {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-4) var(--space-5);
  border-top: 1px solid var(--border-subtle);
}
.archive-count {
  font: var(--text-body-sm);
  color: var(--text-muted);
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
