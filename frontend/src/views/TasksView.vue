<script setup lang="ts">
import { Check, ClipboardCheck, Undo2 } from 'lucide-vue-next'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import AppLayout from '../components/layout/AppLayout.vue'
import AppBanner from '../components/ui/AppBanner.vue'
import AppButton from '../components/ui/AppButton.vue'
import AppCard from '../components/ui/AppCard.vue'
import Badge from '../components/ui/Badge.vue'
import EmptyState from '../components/ui/EmptyState.vue'
import MetricCard from '../components/ui/MetricCard.vue'
import Skeleton from '../components/ui/Skeleton.vue'
import StatusPill from '../components/ui/StatusPill.vue'
import type { ActionStatus } from '../components/ui/StatusPill.vue'
import { apiGet, apiPost } from '../lib/api'
import { useAuthStore } from '../stores/auth'
import { useTasksStore } from '../stores/tasks'
import { useToastStore } from '../stores/toasts'

interface TaskItem {
  id: string
  task: string
  deadline: string
  due_date: string | null
  status: ActionStatus
  assignees: { id: string; name: string }[]
  external_assignees: { id: string; name: string; completed_at: string | null }[]
  meeting_id: string
  meeting_title: string
}

type Scope = 'to_me' | 'by_me' | 'meetings' | 'org'
type StatusFilter = '' | 'open' | 'done' | 'overdue'

interface TaskStats {
  open: number
  overdue: number
  done: number
}

const PAGE_SIZE = 20

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const tasks = useTasksStore()
const toasts = useToastStore()
const items = ref<TaskItem[]>([])
const total = ref(0)
const stats = ref<TaskStats | null>(null)
const loading = ref(true)
const loadingMore = ref(false)
const error = ref<string | null>(null)

// URL is the state: /tasks?tab=by_me&status=open — shareable + clickable-stat target
const scope = computed<Scope>(() => {
  const t = route.query.tab
  if (t === 'by_me' || t === 'meetings') return t
  if (t === 'org' && auth.isAdmin) return 'org'
  return 'to_me'
})
// Landing scopes arrive from clickable dashboard stats; they get a contextual
// third tab while active (the two personal tabs are always there).
const contextTab = computed(() =>
  scope.value === 'meetings' ? 'In my meetings' : scope.value === 'org' ? 'Organization' : null,
)
const statusFilter = computed<StatusFilter>(() => {
  const s = route.query.status
  return s === 'open' || s === 'done' || s === 'overdue' ? s : ''
})

function setTab(tab: Scope) {
  if (tab !== scope.value) router.replace({ query: { ...route.query, tab } })
}
function setStatus(s: StatusFilter) {
  const query = { ...route.query }
  if (s) query.status = s
  else delete query.status
  router.replace({ query })
}

// The list is server-filtered + paged ("Load more"); the tiles/chip counts
// come from the paging-independent /stats aggregate (the meetings pattern).
function listParams(limit: number, offset: number): URLSearchParams {
  const params = new URLSearchParams({
    scope: scope.value,
    limit: String(limit),
    offset: String(offset),
  })
  if (statusFilter.value) params.set('status', statusFilter.value)
  return params
}

async function loadPage(reset: boolean) {
  if (reset) loading.value = true
  else loadingMore.value = true
  const offset = reset ? 0 : items.value.length
  const res = await apiGet<TaskItem[]>(`/api/action-items?${listParams(PAGE_SIZE, offset)}`)
  if (!res.success) {
    error.value = res.error ?? 'Could not load your tasks.'
  } else {
    error.value = null
    const page = res.data ?? []
    items.value = reset ? page : [...items.value, ...page]
    total.value = res.meta?.total ?? items.value.length
  }
  loading.value = false
  loadingMore.value = false
}

async function loadStats() {
  const res = await apiGet<TaskStats>(`/api/action-items/stats?scope=${scope.value}`)
  if (res.success && res.data) stats.value = res.data
}

// After mark-done/undo: re-fetch the already-loaded window in place (a reset
// to page 1 would collapse what the user has scrolled through) + fresh counts.
async function refreshInPlace() {
  const keep = Math.min(Math.max(items.value.length, PAGE_SIZE), 100)
  const res = await apiGet<TaskItem[]>(`/api/action-items?${listParams(keep, 0)}`)
  if (res.success) {
    items.value = res.data ?? []
    total.value = res.meta?.total ?? items.value.length
  }
  void loadStats()
}

function isOverdue(item: TaskItem): boolean {
  if (item.status === 'done' || !item.due_date) return false
  return new Date(`${item.due_date}T23:59:59`) < new Date()
}

const counts = computed(() => ({
  open: stats.value?.open ?? 0,
  overdue: stats.value?.overdue ?? 0,
  done: stats.value?.done ?? 0,
}))

function formatDue(iso: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}
/** Mark-done/undo apply to items assigned to ME (also visible on the By-me tab
 * when I delegated to myself). */
function canComplete(item: TaskItem): boolean {
  return item.assignees.some((a) => a.id === auth.user?.id)
}

async function complete(item: TaskItem) {
  const res = await apiPost(`/api/action-items/${item.id}/complete`)
  if (!res.success) {
    toasts.error(res.error ?? 'Could not mark that done.')
    return
  }
  toasts.success('Marked done')
  await refreshInPlace()
  void tasks.refresh() // keep the sidebar badge in sync
}
async function undo(item: TaskItem) {
  const res = await apiPost(`/api/action-items/${item.id}/reopen`)
  if (!res.success) {
    toasts.error(res.error ?? 'Could not undo that.')
    return
  }
  toasts.success('Marked as not done')
  await refreshInPlace()
  void tasks.refresh()
}

watch(scope, () => {
  void loadPage(true)
  void loadStats()
}, { immediate: true })
watch(statusFilter, () => loadPage(true))

const FILTERS: { value: StatusFilter; label: string }[] = [
  { value: '', label: 'All' },
  { value: 'open', label: 'Open' },
  { value: 'overdue', label: 'Overdue' },
  { value: 'done', label: 'Done' },
]
function chipCount(f: StatusFilter): number | null {
  if (f === 'open') return counts.value.open
  if (f === 'overdue') return counts.value.overdue
  if (f === 'done') return counts.value.done
  return null
}
</script>

<template>
  <AppLayout>
    <div class="tasks">
      <header class="page-head">
        <div>
          <p class="page-eyebrow label">Tasks</p>
          <p class="page-sub">
            Everything assigned to you and by you, pulled straight from your meetings.
          </p>
        </div>
        <div class="scope-tabs" role="group" aria-label="Whose tasks to show">
          <button
            type="button"
            class="scope-tab"
            :class="{ 'scope-tab--active': scope === 'to_me' }"
            :aria-pressed="scope === 'to_me'"
            @click="setTab('to_me')"
          >
            To me
          </button>
          <button
            type="button"
            class="scope-tab"
            :class="{ 'scope-tab--active': scope === 'by_me' }"
            :aria-pressed="scope === 'by_me'"
            @click="setTab('by_me')"
          >
            By me
          </button>
          <button v-if="contextTab" type="button" class="scope-tab scope-tab--active" aria-pressed="true">
            {{ contextTab }}
          </button>
        </div>
      </header>

      <!-- One-big-number strip; every tile is a door onto its filter -->
      <div class="stat-strip">
        <button type="button" class="tile-btn" @click="setStatus('open')">
          <MetricCard label="Open" :value="counts.open" tone="neutral" />
        </button>
        <button type="button" class="tile-btn" @click="setStatus('overdue')">
          <MetricCard label="Overdue" :value="counts.overdue" :tone="counts.overdue ? 'attention' : 'neutral'" />
        </button>
        <button type="button" class="tile-btn" @click="setStatus('done')">
          <MetricCard label="Done" :value="counts.done" tone="done" />
        </button>
      </div>

      <div class="status-filters" role="group" aria-label="Filter by status">
        <button
          v-for="f in FILTERS"
          :key="f.label"
          type="button"
          class="filter-chip"
          :class="{ 'filter-chip--active': statusFilter === f.value }"
          :aria-pressed="statusFilter === f.value"
          @click="setStatus(f.value)"
        >
          {{ f.label }}
          <span v-if="chipCount(f.value) !== null" class="chip-count">{{ chipCount(f.value) }}</span>
        </button>
      </div>

      <AppBanner v-if="error" tone="error">{{ error }}</AppBanner>

      <div v-if="loading" class="skeletons">
        <Skeleton v-for="i in 3" :key="i" height="64px" radius="var(--radius-lg)" />
      </div>

      <EmptyState v-else-if="items.length === 0 && scope === 'to_me' && !statusFilter" title="You're all clear" compact>
        Nothing is assigned to you right now. New tasks appear here when a meeting owner assigns you one.
      </EmptyState>
      <EmptyState v-else-if="items.length === 0 && scope === 'by_me' && !statusFilter" title="Nothing delegated" compact>
        Tasks you assign to teammates from a meeting will show up here, so you can see what's moving.
      </EmptyState>
      <p v-else-if="items.length === 0" class="muted">No tasks match this view.</p>

      <AppCard v-else padding="none" class="items-card">
        <ul class="items">
          <li
            v-for="item in items"
            :key="item.id"
            class="item"
            :class="{ 'item--overdue': isOverdue(item), 'item--done': item.status === 'done' }"
          >
            <span class="row-ic-wrap"><ClipboardCheck class="row-ic" aria-hidden="true" /></span>
            <div class="item-main">
              <span class="item-task" :class="{ 'item-task--done': item.status === 'done' }">
                {{ item.task }}
              </span>
              <RouterLink :to="`/meetings/${item.meeting_id}`" class="item-meeting">
                {{ item.meeting_title }} · {{ item.deadline }}
                <template v-if="item.due_date"> · due {{ formatDue(item.due_date) }}</template>
                <template v-if="scope !== 'to_me' && item.assignees.length">
                  · {{ item.assignees.map((a) => a.name).join(', ') }}</template>
                <template v-if="item.external_assignees.length">
                  · {{ item.external_assignees.map((e) => `${e.name} (ext)`).join(', ') }}</template>
              </RouterLink>
            </div>
            <div class="item-side">
              <Badge v-if="isOverdue(item)" tone="danger">Overdue</Badge>
              <StatusPill :status="item.status" />
              <template v-if="canComplete(item)">
                <button v-if="item.status !== 'done'" type="button" class="chip" @click="complete(item)">
                  <Check class="chip-ic" aria-hidden="true" />Mark done
                </button>
                <button v-else type="button" class="chip" @click="undo(item)">
                  <Undo2 class="chip-ic" aria-hidden="true" />Undo
                </button>
              </template>
            </div>
          </li>
        </ul>
      </AppCard>

      <div v-if="items.length < total" class="load-more">
        <AppButton variant="secondary" size="sm" :loading="loadingMore" @click="loadPage(false)">
          Load more
        </AppButton>
        <span class="load-more-count">Showing {{ items.length }} of {{ total }}</span>
      </div>
    </div>
  </AppLayout>
</template>

<style scoped>
.tasks { display: flex; flex-direction: column; gap: var(--space-5); }
.muted { color: var(--text-muted); }

.page-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: var(--space-5);
}
.page-eyebrow { margin-bottom: var(--space-2); }
.page-sub {
  font: var(--text-body);
  color: var(--text-muted);
  max-width: 52ch;
}

.stat-strip {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: var(--space-3);
}
.tile-btn {
  border: none;
  background: none;
  padding: 0;
  text-align: left;
  cursor: pointer;
  border-radius: var(--radius-lg);
}
.tile-btn > * { height: 100%; }
.tile-btn:hover :deep(.metric-card),
.tile-btn:hover > * { box-shadow: var(--shadow-md); }
.tile-btn:focus-visible {
  outline: none;
  box-shadow: 0 0 0 3px var(--ring-color, rgba(231, 71, 21, 0.28));
}

/* Same segmented-control language as the dashboard scope switch */
.scope-tabs {
  display: inline-flex;
  padding: var(--space-1);
  background: var(--surface-sunken);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill);
  flex: none;
}
.scope-tab {
  border: none;
  background: transparent;
  padding: var(--space-2) var(--space-4);
  border-radius: var(--radius-pill);
  font: var(--fw-medium) var(--fs-sm) var(--font-body);
  color: var(--text-muted);
  cursor: pointer;
  transition:
    background var(--dur-fast) var(--ease-standard),
    color var(--dur-fast) var(--ease-standard);
}
.scope-tab:hover { color: var(--text-strong); }
.scope-tab--active {
  background: var(--surface-card);
  color: var(--text-strong);
  font-weight: var(--fw-semibold);
  box-shadow: var(--shadow-xs);
}

.status-filters { display: inline-flex; gap: var(--space-2); flex-wrap: wrap; }
.filter-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--surface-card);
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-pill);
  font: var(--fw-medium) var(--fs-sm) var(--font-body);
  color: var(--text-muted);
  cursor: pointer;
  transition:
    border-color var(--dur-fast) var(--ease-standard),
    color var(--dur-fast) var(--ease-standard);
}
.filter-chip:hover { color: var(--text-strong); }
.filter-chip--active {
  border-color: var(--orange-500);
  color: var(--orange-600, var(--orange-500));
  font-weight: var(--fw-semibold);
}
.chip-count {
  font-size: var(--fs-2xs);
  font-variant-numeric: tabular-nums;
  color: var(--text-muted);
}
.filter-chip--active .chip-count { color: inherit; }

.skeletons { display: flex; flex-direction: column; gap: var(--space-3); }

.load-more {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-2);
}
.load-more-count {
  font: var(--text-body-sm);
  color: var(--text-muted);
}

.items-card { overflow: hidden; }
.items { list-style: none; }
.item {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-3) var(--space-5);
  border-bottom: 1px solid var(--border-subtle);
  border-left: 4px solid transparent;
  transition: background var(--dur-fast) var(--ease-standard);
}
.item:last-child { border-bottom: none; }
.item:hover { background: var(--surface-app); }
.item--overdue { border-left-color: var(--red-500); }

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
.row-ic { width: 18px; height: 18px; color: var(--navy-700); }
.item--overdue .row-ic-wrap { background: var(--orange-050, var(--surface-accent-soft)); }
.item--overdue .row-ic { color: var(--orange-500); }
.item--done .row-ic-wrap { background: var(--green-100); }
.item--done .row-ic { color: var(--green-500); }

.item-main { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0; }
.item-task { font-family: var(--font-display); font-weight: var(--fw-semibold); color: var(--text-strong); }
.item-task--done { text-decoration: line-through; color: var(--text-muted); }
.item-meeting { font: var(--text-body-sm); color: var(--text-muted); }

.item-side {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex: none;
  flex-wrap: wrap;
  justify-content: flex-end;
}

/* Action chips — the archive-row idiom, as buttons */
.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  min-height: 32px;
  border: 1.5px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--surface-card);
  font-family: var(--font-ui);
  font-size: var(--fs-2xs);
  font-weight: var(--fw-semibold);
  color: var(--text-strong);
  cursor: pointer;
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
.chip-ic { width: 14px; height: 14px; }

@media (max-width: 760px) {
  .page-head {
    flex-direction: column;
    gap: var(--space-3);
  }
}
@media (max-width: 639px) {
  .item { flex-wrap: wrap; }
  .item-side {
    width: 100%;
    justify-content: flex-start;
    padding-left: calc(36px + var(--space-4));
  }
}
</style>
